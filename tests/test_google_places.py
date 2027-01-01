"""Google Maps over plain HTTP: ids, shortlist links, proven matches and ratings beside the platforms' own.

Nothing here reaches the network. The records are made up but have the real shape.
"""
import argparse
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.integration.google_facts import GoogleFacts
from tabetai.application.workspace.favorites import favorite
from tabetai.domain.google_place import find_place, place_id, shortlist_links
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.adapters import google_maps
from tabetai.providers.clients import google_places

FEATURE = "0x60188bef15f63c2f:0x8256cf183245f561"
PLACE_ID = "ChIJLzz2Fe-LGGARYfVFMhjPVoI"


def record(name="架空亭 本店", feature=FEATURE, phone="03-1234-5678", address="東京都中央区銀座6丁目3−7", lat=35.67143,
           lng=139.7611, rating=4.5, reviews=386, **more):
    row = [None] * 204
    row[4] = [None] * 7 + [rating, reviews]
    row[9], row[10], row[11], row[39] = [None, None, lat, lng], feature, name, address
    row[78], row[178] = place_id(feature), [[phone]]
    row[32] = [[None, "短い紹介"], [None, "長い紹介"]]
    for key, value in more.items():
        row[int(key[1:])] = value
    return row


def answer(*records):
    return ")]}'\n" + json.dumps([["q", [[None] * 14 + [r] for r in records]]])


def saved(place, **more):
    return {"name": place["name"], "url": "https://example.com/" + place["name"], "place": {
        "name": place["name"], "address": place["address"], "telephone": place["telephone"],
        "geo": {"lat": place["lat"], "lng": place["lng"]}}, **more}


def places(*records):
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, TABETAI_CACHE_DIR=folder):
        return google_places.search("x", fetch=lambda url, timeout: answer(*records))


MAIN = places(record())[0]
SISTER = places(record("架空亭 No.9", "0x60188bcbd7f8359d:0x93994974166e8d6", "03-1234-9999"))[0]


class Ids(unittest.TestCase):
    def test_feature_id_gives_the_public_place_id(self):
        self.assertEqual(place_id(FEATURE), PLACE_ID)

    def test_links_hold_at_most_twenty_places_and_stay_short(self):
        ids = [place_id(f"0x60188bef15f63c2f:0x{n:x}") for n in range(1, 42)]
        links = shortlist_links(ids + ids[:3])
        self.assertEqual([len(part) for _, part in links], [20, 20, 1])
        for url, part in links:
            query = parse_qs(urlsplit(url).query)
            self.assertEqual((query["api"], query["map_action"]), (["1"], ["shortlist"]))
            self.assertEqual(query["place_ids"][0].split(","), part)
            self.assertLess(len(url), 2048)

    def test_a_link_never_takes_another_text_as_an_id(self):
        with self.assertRaises(ValueError):
            shortlist_links(["ChIJ&evil=1"])


class Client(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, TABETAI_CACHE_DIR=folder.name)
        env.start()
        self.addCleanup(env.stop)

    def test_reads_the_facts_of_a_place(self):
        self.assertEqual({k: MAIN[k] for k in ("place_id", "rating", "reviews", "telephone", "about")}, {
            "place_id": PLACE_ID, "rating": 4.5, "reviews": 386, "telephone": "03-1234-5678", "about": "長い紹介"})

    def test_same_metadata_response_fills_branch_price_without_a_second_lookup(self):
        rec = [None] * 204
        rec[203] = [[[None, 5, [2027, 1, 1], [[None, [[6, 0], [10, 0]]]], 1, 1]]]
        rec[4] = [None, None, "$40–50"]
        rec[10], rec[78], rec[178] = FEATURE, PLACE_ID, [["03-1234-5678"]]
        with patch.object(google_places, "_read", return_value=[None] * 6 + [rec]) as read:
            meta = google_places._read_meta(FEATURE, "ja", None, None)
            read.assert_called_once()
            self.assertEqual(meta["price_range"], "$40–50")
            self.assertEqual(meta["telephone"], "03-1234-5678")
            self.assertEqual(meta["dated_hours"]["2027-01-01"], {"status": "special", "intervals": [[360, 600]]})
            rec[10] = "0x1:0x2"
            self.assertEqual(google_places._read_meta(FEATURE, "ja", None, None), {})
        google = GoogleFacts(None, lambda _: [], stars=lambda _: meta)
        self.addCleanup(google.stop)
        for price, expected in (("$$", "$40–50"), ("$10–20", "$10–20")):
            url = google_places.place_link(price, PLACE_ID)
            google.start(dict(url=url, name="Shop", price_range=price, geo={"lat": 35.67, "lng": 139.76}), {})
            google.settle([url], 2)
            self.assertEqual(google.of(url)["price_range"], expected)
            self.assertEqual(google.opening(url)["dated_hours"], meta["dated_hours"])

    def test_place_extracts_photos_and_price_range(self):
        def shot(name, sent_with):
            return [name, *[None] * 5, [f"https://lh3.googleusercontent.com/grass-cs/{name}=w114-h86-k-no"], *[None] * 14,
                    [*[None] * 6, [*[None] * 5, [None, None, sent_with]]]]

        rec = [None] * 179
        rec[4] = [None, None, None, None, None, None, None, 4.5, 100]
        rec[9] = [None, None, 35.67, 139.76]
        rec[10] = FEATURE
        rec[11] = "Sample Sushi"
        rec[72] = [[
            shot("SAMPLE", "bizbuilder:gmb_on_local_universal_desktop"), shot("GUEST", "photos:gmm_android"), shot("UNKNOWN", None),
        ]]
        def review_with_price(label):
            return [[None, None, [None, None, None, None, None, None, [[["GUIDED_DINING_PRICE_RANGE"], None, [[[None, label]]]]]]]]
        rec[175] = [None] * 10
        rec[175][9] = [[[review_with_price("$40–50"), review_with_price("$100+"), review_with_price("$100+")]]]
        parsed = google_places._place(rec)
        self.assertEqual(parsed["price_range"], "$100+")
        def coded(*codes):
            guests = [[[None, None, [*[None] * 6, [[["GUIDED_DINING_PRICE_RANGE"], None, [[[[code], "超過"]]]]]]]] for code in codes]
            return google_places._place([*rec[:175], [*[None] * 9, [[guests]]], *rec[176:]])["price_range"]
        # The middle guest, whatever the order and the language of the label.
        self.assertEqual(coded("E:GBP_90_TO_100", "E:GBP_60_TO_70", "E:GBP_30_TO_40"), "GBP 60–70")
        self.assertEqual(coded("E:THB_2000_UP"), "THB 2000+")
        self.assertEqual(parsed["photos"], ["https://lh3.googleusercontent.com/grass-cs/SAMPLE=w1200"])
        self.assertEqual(parsed["photo_url"], parsed["photos"][0])
        self.assertEqual(google_places._DINING_KEYS["GUIDED_DINING_PARKING_OPTIONS"], "parking_options")
        self.assertEqual(google_places._DINING_KEYS["GUIDED_DINING_VEGETARIAN_OPTIONS_TIPS"], "vegetarian_options")
        self.assertEqual(google_places._DINING_KEYS["GUIDED_DINING_SEATING_TYPE"], "seating")
        self.assertEqual(google_places._DINING_KEYS["GUIDED_DINING_DISH_RECOMMENDATION"], "recommended_dishes")
        rec[100] = [None, [["accessibility", "Accessibility", [[None, "Wheelchair accessible entrance"]]]]]
        self.assertEqual(google_places._place(rec)["amenities"], {"accessibility": ["Wheelchair accessible entrance"]})
        rec_agg = list(rec)
        rec_agg[4] = [None] * 10 + ["US$10 到 US$20"]
        self.assertEqual(google_places._place(rec_agg)["price_range"], "US$10 到 US$20")

    def test_drops_records_it_cannot_trust(self):
        self.assertEqual(places(record(feature="0x0:0x8256cf183245f561"), record(f78="ChIJsomethingelse"), record(f9=None)), [])

    def test_no_result_is_empty_and_another_page_is_an_error(self):
        self.assertEqual(google_places.search("x", fetch=lambda url, timeout: ")]}'\n[[\"x\"]]"), [])
        with self.assertRaises(ValueError):
            google_places.search("x", fetch=lambda url, timeout: "<html>")

    def test_review_lines_hold_no_writer(self):
        lines = [None, [[["https://maps/contrib/1", None, "photo"], '"おいしい"', *[None] * 5, None, "1083424", 5]]]
        data = [None] * 6 + [record(f31=lines)]
        found = google_places.highlights(FEATURE, fetch=lambda url, timeout: ")]}'\n" + json.dumps(data))
        self.assertEqual(found, [{"rating": 5, "excerpt": "おいしい"}])

    def test_a_refusal_pauses_every_later_lookup(self):
        asked = []

        def refuse(url, timeout):
            asked.append(url)
            raise HTTPError(url, 429, "slow down", None, io.BytesIO())
        for _ in range(2):
            with self.assertRaises(HTTPError):
                google_places.search("x", fetch=refuse)
        self.assertEqual(len(asked), 1)

    def _batch_answer(self, items, next_page=None, limited=True):
        payload = [None, next_page, items, None, None, limited]
        line = json.dumps([["wrb.fr", "qv9Egd", json.dumps(payload)]])
        return ")]}'\n\n123\n" + line + "\n"

    def _review_node(
        self,
        rid="rev-1",
        rating=5,
        created=1797894584398004,
        updated=1797894584398004,
        relative="5 日前",
        lang_info=None,
        entries=None,
        aspects=None,
        likes=0,
        photos=None,
        reply=None,
    ):
        # Reviewer identity slots are filled with dummy PII to verify nothing leaks.
        meta = ["0x0:0x1", None, created, updated, [None, None, ["https://www.google.com/maps/contrib/999"], None, None,
                ["SECRET_USER", "https://lh3.googleusercontent.com/avatar", ["https://www.google.com/maps/contrib/999"], "999"]],
                None, relative, None]
        body = [[rating], None, photos, None, None, None, aspects] + [None] * 7 + [lang_info, entries]
        like_node = [None] * 6 + [[None, [[1, likes]]]]
        return [[rid, meta, body, reply, like_node]]

    def test_reviews_parses_full_text_translation_aspects_and_strips_pii(self):
        aspects = [
            [["GUIDED_DINING_FOOD_ASPECT"], "食事", None, None, None, None, None, None, None, None, None, [5]],
            [["GUIDED_DINING_SERVICE_ASPECT"], "サービス", None, None, None, None, None, None, None, None, None, [4]],
            [["GUIDED_DINING_PRICE_RANGE"], "費用", [[[["E:JPY_6000_TO_7000"], "￥6,000～7,000"]]]],
        ]
        photos = [["p1", ["p1", 10, 12, None, None, None, ["https://lh3.googleusercontent.com/photo-1"]]]]
        reply = [None, 1797894600000000] + [None] * 12 + [[["ご来店ありがとうございます"]]]
        raw_items = [
            self._review_node(
                rid="rev-trans",
                rating=4,
                lang_info=["ja", "zh-Hant", "日文", "中文", True],
                entries=[["とても美味しい"], ["非常好吃"]],
                aspects=aspects,
                likes=7,
                photos=photos,
                reply=reply,
            ),
            self._review_node(rid="rev-trans", rating=4),  # duplicate id must be dropped
        ]
        meta_data = [None] * 6 + [record(f175=[None, None, None, [11, 9, 23, 94, 249]], f153=[[[None, "カクテル", None, [None, None, None, None, 86]]]])]
        posted = []

        def fake_post(url, body, timeout):
            posted.append((url, body.decode("utf-8")))
            return self._batch_answer(raw_items, next_page=None, limited=True)

        result = google_places.reviews(
            FEATURE,
            lang="zh-TW",
            sort="newest",
            fetch=lambda url, timeout: ")]}'\n" + json.dumps(meta_data),
            post=fake_post,
        )
        self.assertIn("rpcids=qv9Egd", posted[0][0])
        self.assertIn("hl=zh-TW", posted[0][0])
        self.assertEqual(result["histogram"], {"5": 249, "4": 94, "3": 23, "2": 9, "1": 11})
        self.assertEqual(result["topics"], [{"label": "カクテル", "count": 86}])
        self.assertNotIn("next_page", result)
        self.assertNotIn("limited", result)
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual(item["review_id"], "rev-trans")
        self.assertEqual(item["text"], "非常好吃")
        self.assertEqual(item["original_text"], "とても美味しい")
        self.assertEqual(item["language"], "ja")
        self.assertTrue(item["translated"])
        self.assertEqual(item["aspects"], {"food": 5, "service": 4})
        self.assertEqual(item["dining"], {"price_range": "￥6,000～7,000"})
        self.assertEqual(item["likes"], 7)
        self.assertEqual(item["photos"], ["https://lh3.googleusercontent.com/photo-1"])
        self.assertEqual(item["owner_reply"]["text"], "ご来店ありがとうございます")
        dumped = json.dumps(result, ensure_ascii=False)
        for forbidden in ("SECRET_USER", "contrib/999", "googleusercontent.com/avatar"):
            self.assertNotIn(forbidden, dumped)

    def test_reviews_keeps_relative_time_when_timestamp_missing(self):
        raw_items = [self._review_node(rid="rev-rel", created=None, updated=None, relative="2 週間前", entries=[["良い"]])]
        result = google_places.reviews(
            FEATURE,
            include_meta=False,
            post=lambda url, body, timeout: self._batch_answer(raw_items),
        )
        self.assertEqual(result["items"][0]["published_at"], "2 週間前")
        self.assertTrue(result["items"][0]["published_at_relative"])

    def test_reviews_refusal_pauses_later_calls(self):
        asked = []

        def refuse(url, body, timeout):
            asked.append(url)
            raise HTTPError(url, 403, "forbidden", None, io.BytesIO())

        for _ in range(2):
            with self.assertRaises(HTTPError):
                google_places.reviews(FEATURE, include_meta=False, post=refuse)
        self.assertEqual(len(asked), 1)

    def test_reviews_union_dedupes_sort_and_language_subsets(self):
        # Fictional subsets: each sort/language pair answers its own five ids.
        def fake_post(url, body, timeout):
            hl = url.split("hl=")[1].split("&")[0]
            payload = json.loads(json.loads(parse_qs(body.decode())["f.req"][0])[0][0][1])
            sort = payload[12][0]
            items = [self._review_node(rid=f"{hl}-{sort}-{n}", entries=[[f"架空の感想{n}"]])
                     for n in range(5)]
            return self._batch_answer(items)

        result = google_places.reviews_union(FEATURE, lang="ja", include_meta=False, post=fake_post)
        # Relevant subsets reach the target, so extreme-sort calls are saved.
        self.assertEqual(result["union"]["calls"], 9)
        self.assertEqual(result["union"]["unique"], 45)
        self.assertEqual(result["union"]["rating_basis"], "histogram_only")
        self.assertEqual(len({item["review_id"] for item in result["items"]}), 45)
        self.assertNotIn("SECRET_USER", json.dumps(result, ensure_ascii=False))

    def test_union_langs_follow_place_country(self):
        self.assertEqual(google_places.union_langs("ja", "JP"),
                         ("en", "zh-TW", "ko", "zh-CN", "es"))
        self.assertEqual(google_places.union_langs("en", "US"),
                         ("es", "zh-TW", "ko", "ja", "zh-CN"))
        self.assertEqual(google_places.union_langs("ko", "KR"),
                         ("en", "ja", "zh-TW", "zh-CN", "es"))
        self.assertEqual(google_places.union_langs("th", "TH"),
                         ("en", "zh-TW", "ja", "ko", "es"))
        self.assertNotIn("ja", google_places.union_langs("ja"))

    def _boq_record(self, rid, rating=5, millis="1797894584398", text="架空の感想",
                    translated=None, lang="ja"):
        rec = [None] * 49
        rec[1] = rating
        rec[2] = ["5 日前", None, millis]
        rec[3] = ["SECRET_USER", "https://lh3.googleusercontent.com/avatar",
                  "https://www.google.com/maps/contrib/999"]
        rec[5] = rid
        rec[10] = "https://www.google.com/maps/contrib/999"
        rec[12] = "https://lh3.googleusercontent.com/avatar"
        rec[14] = [["https://lh3.googleusercontent.com/photo-1"]]
        rec[26] = lang
        rec[27] = text
        rec[28] = text
        if translated:
            rec[37] = translated
            rec[43] = 1
        return rec

    def _boq_answer(self, records, token=None):
        node = [None, None, records, None, None, None, token]
        data = [None, [None] * 10 + [node]]
        return ")]}'\n" + json.dumps(data)

    def test_reviews_newest_pages_without_keeping_tokens_or_pii(self):
        asked = []

        def fake_fetch(url, timeout):
            asked.append(url)
            if "GetLocalBoqProxy" not in url:
                meta = [None] * 6 + [record(f175=[None, None, None, [11, 9, 23, 94, 249]])]
                return ")]}'\n" + json.dumps(meta)
            token = parse_qs(urlsplit(url).query)["reqpld"][0]
            if "page-2" in token:
                return self._boq_answer([
                    self._boq_record("rev-2", text="二ページ目", translated="第二頁"),
                ])
            return self._boq_answer([
                self._boq_record("rev-1", text="一ページ目"),
                self._boq_record("rev-1", text="重複"),
            ], token="page-2")

        result = google_places.reviews_newest(FEATURE, lang="zh-TW", limit=30, fetch=fake_fetch)
        self.assertEqual([item["review_id"] for item in result["items"]], ["rev-1", "rev-2"])
        self.assertEqual(result["items"][1]["text"], "第二頁")
        self.assertEqual(result["items"][1]["original_text"], "二ページ目")
        self.assertEqual(result["newest"]["unique"], 2)
        self.assertEqual(result["histogram"]["5"], 249)
        self.assertEqual(len([url for url in asked if "GetLocalBoqProxy" in url]), 2)
        dumped = json.dumps(result, ensure_ascii=False)
        for forbidden in ("SECRET_USER", "contrib/999", "googleusercontent.com/avatar", "page-2"):
            self.assertNotIn(forbidden, dumped)
        self.assertNotIn("next_page", result)
        self.assertNotIn("token", dumped)

    def test_line_breaks_of_the_newest_feed_are_not_shown_as_tags(self):
        parsed = google_places._parse_boq_review(self._boq_record("rev-1", text="良い店<br><br>また行く &lt;3<br />"))
        self.assertEqual(parsed["text"], "良い店\n\nまた行く <3")

    def test_reviews_newest_refusal_pauses_later_calls(self):
        asked = []

        def refuse(url, timeout):
            asked.append(url)
            raise HTTPError(url, 403, "forbidden", None, io.BytesIO())

        for _ in range(2):
            with self.assertRaises(HTTPError):
                google_places.reviews_newest(FEATURE, include_meta=False, fetch=refuse)
        self.assertEqual(len(asked), 1)

    def test_reviews_chosen_falls_back_to_union_when_newest_is_empty(self):
        def empty_fetch(url, timeout):
            if "GetLocalBoqProxy" in url:
                return self._boq_answer([])
            return ")]}'\n" + json.dumps([None] * 7)

        def fake_post(url, body, timeout):
            return self._batch_answer([self._review_node(rid="union-1", entries=[["架空の感想"]])])

        result = google_places.reviews_chosen(
            FEATURE, lang="ja", fetch=empty_fetch, post=fake_post)
        self.assertEqual(result["items"][0]["review_id"], "union-1")
        self.assertGreaterEqual(result["union"]["unique"], 1)

    def test_reviews_validates_sort_and_feature_id(self):
        with self.assertRaises(ValueError):
            google_places.reviews("not-a-feature", include_meta=False, post=lambda *a, **k: "")
        with self.assertRaises(ValueError):
            google_places.reviews(FEATURE, sort="random", include_meta=False, post=lambda *a, **k: "")


class Match(unittest.TestCase):
    def test_the_phone_tells_sister_shops_apart(self):
        self.assertEqual(find_place(saved(MAIN)["place"], lambda q, near: [SISTER, MAIN]), ("found", [MAIN]))

    def test_an_empty_first_search_tries_the_phone(self):
        asked = []

        def search(query, near):
            asked.append(query)
            return [MAIN] if query == MAIN["telephone"] else []
        self.assertEqual(find_place(saved(MAIN)["place"], search)[0], "found")
        self.assertEqual(asked, [MAIN["name"], MAIN["telephone"]])

    def test_a_latin_name_is_asked_again_in_english_where_the_map_writes_another_script(self):
        shop = {"name": "Sample Kitchen", "address": "199 Sukhumvit Soi 22, Bangkok 10110", "geo": {"lat": 13.7304, "lng": 100.5657}, "market": "TH"}
        thai = {**MAIN, "name": "แซมเปิลคิทเช่น", "address": "199 ซ. สุขุมวิท 22 กรุงเทพมหานคร 10110", "telephone": None, "lat": 13.7304, "lng": 100.5657}
        latin = {**thai, "name": "Sample Kitchen", "address": "199 Sukhumvit 22 Alley, Bangkok 10110"}
        self.assertNotEqual(find_place(shop, lambda q, near: [thai])[0], "found")
        self.assertEqual(find_place(shop, lambda q, near: [thai], lambda q, near: [latin]), ("found", [latin]))
        asked = []
        find_place({**shop, "name": "แซมเปิล"}, lambda q, near: [], lambda q, near: asked.append(q) or [])
        self.assertEqual(asked, [])  # a Thai name needs no English search

    def test_a_wrong_floor_on_google_does_not_hide_the_same_shop(self):
        shop = {"name": "見本亭 新宿本店", "address": "東京都渋谷区代々木2-99-3 見本ビルB1F", "geo": {"lat": 35.6869, "lng": 139.6967},
                "telephone": "03-0000-0000"}
        found = {**MAIN, "name": "見本亭 新宿本店", "address": "〒151-0053 東京都渋谷区代々木２丁目９９−３ 見本ビル １F",
                 "telephone": None, "lat": 35.6868, "lng": 139.6967}
        self.assertEqual(find_place(shop, lambda q, near: [found])[0], "found")
        for other in ({"name": "見本亭"}, {"name": "別の亭 新宿本店"}, {"address": "東京都渋谷区代々木2-98-3 1F"},
                      {"lat": 35.6900}, {"telephone": "03-0000-1111"}):
            self.assertNotEqual(find_place(shop, lambda q, near: [{**found, **other}])[0], "found", other)

    def test_a_numbered_shop_a_room_and_a_hotel_restaurant_are_proven(self):
        spot, near = {"lat": 35.6660, "lng": 139.7700}, {"lat": 35.6661, "lng": 139.7700}
        cases = [
            ({"name": "見本 3號店", "venue_alias": "見本 3号店", "telephone": "03-0000-1112", "address": "東京都中央区築地4-99-1 見本ビル"},
             {"name": "築地伝統握り 見本 3号店", "telephone": "050-0000-0503", "address": "〒104-0045 東京都中央区築地４丁目９９−１ 見本ビル"},
             ({"name": "築地伝統握り 見本 2号店"}, {"telephone": "03-0000-9999"}, {"lat": 35.6700},
              {"address": "東京都中央区築地4-98-1"}, {"name": "別の店 3号店"})),
            ({"name": "燒鳥 Mihon", "venue_alias": "焼き鳥 みほん", "telephone": "090-0000-4890",
              "address": "福岡県福岡市中央区平尾3-99-9 見本プレイス平尾 202"},
             {"name": "焼鳥 みほん", "telephone": "090-0000-4890", "address": "〒810-0014 福岡県福岡市中央区平尾３丁目９９−９ 見本プレイス平尾２０２"},
             ({"telephone": "090-0000-0000"}, {"address": "福岡県福岡市中央区平尾3-99-9 見本プレイス平尾 301"})),
            ({"name": "Mihon Gallery／見本ホテル京都", "telephone": "075-000-7150", "address": "京都府京都市下京区見本町466"},
             {"name": "Mihon Gallery - Mihon Hotel Kyoto", "telephone": "075-000-7150", "address": "京都府京都市下京区見本町４６６ ホーム1"},
             ({"name": "Mihon Dining - Mihon Hotel Kyoto"}, {"lat": 35.6700})),
        ]
        for shop, google, others in cases:
            found = {**MAIN, **near, **google}
            self.assertEqual(find_place({**shop, "geo": spot}, lambda q, n: [found])[0], "found", shop["name"])
            for other in others:
                self.assertNotEqual(find_place({**shop, "geo": spot}, lambda q, n: [{**found, **other}])[0], "found", other)

    def test_another_shop_is_not_taken(self):
        other = {**MAIN, "name": "別の店", "telephone": "03-0000-1111", "lat": 35.70, "address": "東京都新宿区新宿1丁目1−1"}
        self.assertEqual(find_place(saved(MAIN)["place"], lambda q, near: [other]), ("not_found", []))


class Favorites(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "favorites.json"

    def run_command(self, command, favorites=None, search=lambda q, near: [], **options):
        if favorites is not None:
            self.file.write_text(json.dumps({"favorites": favorites}))
        args = argparse.Namespace(fav_cmd=command, file=str(self.file), **{"index": None, "pick": None, **options})
        return favorite(args, render_favorites=None, find_google=search)

    def stored(self):
        return json.loads(self.file.read_text())["favorites"]

    def test_maps_links_the_proven_places_and_names_the_rest(self):
        def search(query, near):
            if query == "壊れた店":
                raise OSError("offline")
            return [MAIN] if query == MAIN["name"] else []
        out = self.run_command("maps", [saved(MAIN), {"name": "無い店"}, {"name": "壊れた店"}], search)
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["links"][0]["url"].endswith("place_ids=" + PLACE_ID))
        self.assertEqual([x["name"] for x in out["not_found"]], ["無い店"])
        self.assertEqual([x["name"] for x in out["failed"]], ["壊れた店"])
        self.assertEqual([x.get("google", {}).get("place_id") for x in self.stored()], [PLACE_ID, None, None])

    def test_a_stored_id_needs_no_lookup(self):
        def search(query, near):
            self.fail("looked up again")
        out = self.run_command("maps", [saved(MAIN, google={"place_id": PLACE_ID})], search)
        self.assertEqual(out["links"][0]["places"], [MAIN["name"]])

    def test_an_unsure_place_waits_for_the_users_choice(self):
        vague = {"name": "架空亭", "place": {"name": "架空亭"}}
        out = self.run_command("maps", [vague], lambda q, near: [MAIN, SISTER])
        self.assertEqual(out["links"], [])
        choice = out["unsure"][0]["choices"][1]["place_id"]
        out = self.run_command("maps", None, lambda q, near: [MAIN, SISTER], pick=[f"1={choice}"])
        self.assertEqual(out["count"], 1)
        self.assertEqual(self.stored()[0]["google"]["place_id"], choice)

    def test_a_choice_that_google_does_not_offer_is_refused(self):
        out = self.run_command("maps", [{"name": "架空亭"}], lambda q, near: [SISTER], pick=[f"1={PLACE_ID}"])
        self.assertEqual((out["links"], out["unsure"][0]["index"]), ([], 1))

    def add(self, search, **row):
        summary = self.file.with_name("summary.json")
        summary.write_text(json.dumps({"restaurants": [{**saved(MAIN), "rank": 1, **row}]}))
        return self.run_command("add", None, search, summary=str(summary), rank=1)

    def test_add_stores_the_id_and_says_when_it_could_not(self):
        self.assertEqual(self.add(lambda q, near: [MAIN])["google_maps"], "found")
        self.assertEqual(self.stored()[0]["google"]["place_id"], PLACE_ID)

        def offline(query, near):
            raise OSError("offline")
        self.assertEqual(self.add(offline)["google_maps"], "failed")
        self.assertEqual(len(self.stored()), 1)

    def test_add_keeps_the_id_the_recommendation_found(self):
        self.assertEqual(self.add(None, google={"place_id": PLACE_ID})["google_maps"], "found")


class Beside(unittest.TestCase):
    """Google's rating stands next to the platform's own."""

    def facts(self, search, highlights=lambda feature: [{"rating": 5, "excerpt": "おいしい"}], reviews=None):
        google = GoogleFacts(search, highlights, reviews)
        self.addCleanup(google.stop)
        row = {"url": "u", "name": MAIN["name"]}
        google.start(row, saved(MAIN)["place"])
        google.settle(["u"], 5)
        return google.of("u")

    def test_every_non_map_provider_can_join_the_same_branch(self):
        from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS

        google = GoogleFacts(lambda *_: [MAIN], lambda _: [])
        self.addCleanup(google.stop)
        providers = set(PLATFORMS) - {MAP_SOURCE}
        for provider in providers:
            row = {"url": provider, "name": MAIN["name"], "provider": provider}
            google.start(row, saved(MAIN)["place"])
        google.settle(providers, 5)
        for provider in providers:
            with self.subTest(provider=provider):
                found = google.of(provider)
                self.assertEqual((found["place_id"], found["address"]), (MAIN["place_id"], MAIN["address"]))

    def test_rating_and_lines_of_a_proven_place(self):
        found = self.facts(lambda q, near: [MAIN])
        self.assertEqual((found["rating"], found["reviews"], found["highlights"][0]["excerpt"]), (4.5, 386, "おいしい"))

    def test_a_place_from_google_maps_is_not_searched_for_again(self):
        row = google_maps._row(MAIN, "上野")
        google = GoogleFacts(lambda *_: self.fail("searched"), lambda feature: [{"feature": feature}])
        self.addCleanup(google.stop)
        google.start(row, {"name": row["name"], "geo": None, "guest_price_text": "¥1,000"})
        google.settle([row["url"]], 5)
        found = google.of(row["url"])
        self.assertEqual((found["rating"], found["reviews"], found["place_id"], found["price_range"]), (4.5, 386, PLACE_ID, "¥1,000"))
        self.assertEqual(found["highlights"], [{"feature": MAIN["feature"]}])

    def test_a_place_found_by_name_takes_the_spend_from_its_own_page(self):
        google = GoogleFacts(lambda *_: [{key: value for key, value in MAIN.items() if key != "price_range"}], lambda _: [],
                             stars=lambda _: {"price_range": "THB 2000+"})
        self.addCleanup(google.stop)
        row = {"url": "https://t.example/1", **saved(MAIN)["place"]}
        google.start(row, {})
        google.settle([row["url"]], 5)
        self.assertEqual(google.of(row["url"])["price_range"], "THB 2000+")

    def test_one_question_is_sent_once(self):
        with patch.object(google_places, "_ANSWERS", {}), patch.object(google_places, "_send", return_value="answer") as send:
            self.assertEqual([google_places._post_plain("u", b"a"), google_places._post_plain("u", b"a")], ["answer"] * 2)
            google_places._post_plain("u", b"b")
        self.assertEqual(send.call_count, 2)

    def test_slow_extras_do_not_hold_a_place(self):
        release = threading.Event()
        self.addCleanup(release.set)
        catalog = google_maps.GoogleMapsCatalog(read=lambda *_a, **_k: {"price_range": "¥1,000"},
                                                reviews=lambda *_a, **_k: release.wait(5) and {})
        with patch.object(google_maps, "EXTRAS_S", 0.1):
            begun = time.monotonic()
            info = catalog.enrich_shortlist(google_maps._row(MAIN, "上野"))
        self.assertLess(time.monotonic() - begun, 2)
        self.assertEqual((info["guest_price_text"], info["reviews_recent"], info["rating"]), ("¥1,000", [], 4.5))

    def test_review_lines_name_the_dishes_they_praise(self):
        found = self.facts(lambda q, near: [MAIN], highlights=lambda feature: [{"rating": 5, "excerpt": "「おでん」が人気でした"}])
        self.assertEqual(found["dish_mentions"][0]["name"], "おでん")

    def test_reviews_dict_is_merged_into_google_field(self):
        payload = {
            "histogram": {"5": 249, "4": 94, "3": 23, "2": 9, "1": 11},
            "topics": [{"label": "カクテル", "count": 86}],
            "items": [{"review_id": "r1", "rating": 5, "text": "最高でした"}],
            "next_page": None,
            "limited": True,
        }
        found = self.facts(lambda q, near: [MAIN], reviews=lambda feature: payload)
        self.assertEqual(found["histogram"]["5"], 249)
        self.assertEqual(found["topics"], [{"label": "カクテル", "count": 86}])
        self.assertEqual(found["items"][0]["text"], "最高でした")
        self.assertTrue(found["limited"])

    def test_an_unsure_or_failed_lookup_leaves_it_out(self):
        def offline(query, near):
            raise OSError("offline")
        self.assertIsNone(self.facts(lambda q, near: []))
        self.assertIsNone(self.facts(offline))

    def test_failed_lines_keep_the_rating(self):
        def offline(feature):
            raise OSError("offline")
        self.assertNotIn("highlights", self.facts(lambda q, near: [MAIN], offline))

    def test_review_lines_are_waited_for_after_the_place_match(self):
        import time

        def slow_search(query, near):
            time.sleep(0.15)
            return [MAIN]

        def slow_reviews(feature):
            time.sleep(0.15)
            return {"items": [{"review_id": "r1", "rating": 5, "text": "最高でした"}],
                    "sort": "newest", "language": "ja"}

        google = GoogleFacts(slow_search, lambda feature: [], slow_reviews)
        self.addCleanup(google.stop)
        google.start({"url": "u", "name": MAIN["name"]}, saved(MAIN)["place"])
        google.settle(["u"], 0.6)
        found = google.of("u")
        self.assertEqual(found["items"][0]["text"], "最高でした")

    def test_the_card_names_google_beside_the_platform_rating(self):
        google = {**{k: MAIN[k] for k in ("place_id", "url", "rating", "reviews")},
                  "items": [{"review_id": "r1", "rating": 5, "text": "おいしい<b>"}]}
        row = {"name": "架空亭", "url": "https://example.invalid/", "rating": 3.61, "reviews": 120}
        args = argparse.Namespace(lang="zh-TW", date=None, time=None, people=None, budget=None, meal="dinner")
        html = _render_card(1, row, {"google": google}, None, args, "", None, [])
        self.assertRegex(html, r">Google</span>.*?<b>4\.50</b><span>386 ")
        self.assertIn(">3.61<", html)
        self.assertIn("おいしい&lt;b&gt;", html)
        self.assertNotIn(">Google</a>", _render_card(1, row, {}, None, args, "", None, []))


class CountryTest(unittest.TestCase):
    def test_the_edges_of_japan_are_not_its_neighbors(self):
        from tabetai.domain.google_place import country_from_latlng
        places = {
            "JP": {"Tokyo": (35.68, 139.76), "Fukuoka": (33.59, 130.40), "Naha": (26.21, 127.68),
                   "Ishigaki": (24.34, 124.16), "Yonaguni": (24.47, 122.99), "Amami": (28.38, 129.49),
                   "Sasebo": (33.18, 129.72), "Goto": (32.70, 128.84), "Iki": (33.75, 129.69),
                   "Tsushima": (34.20, 129.29), "Wakkanai": (45.42, 141.67)},
            "KR": {"Seoul": (37.57, 126.98), "Busan": (35.16, 129.16), "Ulsan": (35.54, 129.31),
                   "Jeju": (33.50, 126.53), "Yeosu": (34.76, 127.66), "Geoje": (34.88, 128.62)},
            "TW": {"Taipei": (25.03, 121.57), "Hualien": (23.98, 121.61)},
            "CN": {"Shanghai": (31.23, 121.47), "Ningbo": (29.87, 121.55), "Beijing": (39.90, 116.40)},
        }
        for country, cities in places.items():
            for city, point in cities.items():
                with self.subTest(city):
                    self.assertEqual(country_from_latlng(*point), country)


if __name__ == "__main__":
    unittest.main()
