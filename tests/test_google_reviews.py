"""Offline tests for Google Maps review envelope validation and aggregation.

All fixtures are completely fictional. No network calls, cookies, or real review text.
"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.providers.transport.disk_cache import DiskCache
from tabetai import cli
from tabetai.domain.google_reviews import (
    MAX_ENVELOPE_BYTES,
    MAX_REVIEWS,
    ReviewEnvelopeError,
    aggregate_union,
    parse_review_envelope,
    relative_time_bucket,
)


def make_review(
    rating=5,
    relative_time_text="2 個月前",
    text="架空のコメントです。",
    **more,
):
    return {
        "rating": rating,
        "relative_time_text": relative_time_text,
        "edited": False,
        "text": text,
        "text_truncated": False,
        "expanded": True,
        "translated": False,
        **more,
    }


_SAMPLE_TOPICS = (
    "カウンター席で静かに過ごせた", "季節の苺カクテルが爽やかだった", "窓際の眺めが綺麗だった", "店員の案内が丁寧だった",
    "特製カレーのスパイスが効いていた", "ウィスキーの種類が豊富だった", "照明が落ち着いていて心地よい", "二軒目にぴったりな空間だった",
    "フルーツトマトの酸味が絶妙だった", "予約なしでスムーズに入れた", "氷の切り方が美しく見惚れた", "お通しのスープが温かかった",
    "一人でも入りやすい雰囲気だった", "友達とゆっくり会話ができた", "グラスの質感が上品だった", "音楽の音量がちょうど良かった",
    "席の間隔が広く快適だった", "抹茶系の一杯が印象的だった", "夜遅くまで営業していて助かる", "会計が明瞭で安心できた",
    "ジンベースの風味が豊かだった", "旬の梨を使った杯が良かった", "ソファ席が柔らかくて寛げた", "香りが華やかで満足した",
    "常連客とも距離感が良かった", "記念日の利用に喜ばれた", "メニューの説明が分かりやすい", "冷えたおしぼりが嬉しかった",
    "柑橘系の爽快感が抜群だった", "看板が見つけやすくて迷わない", "煙草の匂いが気にならなかった", "紅茶系の一杯が繊細だった",
    "落ち着いた木目の内装が素敵", "料理と酒の相性が良かった", "退店時の見送りが親切だった", "黒糖の甘みが上品だった",
    "雨の日でも駅近で便利だった", "ノンアル対応も充実していた", "グラスの水滴まで丁寧だった", "また別の季節に試したいと思う",
)


def make_envelope(reviews=None, **more):
    base = {
        "source": "google_maps",
        "purpose": "reviews_deep_read",
        "page_url": "https://www.google.com/maps/place/Fictional+Bar",
        "place": {"name": "架空バー", "rating": 4.5, "review_count": 120},
        "captured_at": "2026-12-27T00:00:00Z",
        "login_state": "signed_in",
        "scroll_rounds": 2,
        "reviews": reviews if reviews is not None else [make_review(text=_SAMPLE_TOPICS[i]) for i in range(20)],
        "completeness": {"target": 20, "reached_end": False},
    }
    base.update(more)
    return base


class RelativeTimeBucket(unittest.TestCase):
    def test_buckets_across_languages_and_edited_prefix(self):
        cases = [
            ("剛剛", "1m"),
            ("3 天前", "1m"),
            ("2 週間前", "1m"),
            ("1 month ago", "1m"),
            ("2 個月前", "3m"),
            ("上次編輯：3 個月前", "3m"),
            ("Edited 5 months ago", "1y"),
            ("1 年前", "1y"),
            ("2 years ago", "older"),
            ("3년 전", "older"),
            ("不詳的時間", "unknown"),
            ("", "unknown"),
        ]
        for label, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(relative_time_bucket(label), expected)


class Validation(unittest.TestCase):
    def test_rejects_bad_source_purpose_host_and_oversize(self):
        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(source="other")))
        self.assertEqual(ctx.exception.code, "envelope_invalid_source")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(purpose="wrong")))
        self.assertEqual(ctx.exception.code, "envelope_invalid_purpose")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(page_url="https://evil.example/maps")))
        self.assertEqual(ctx.exception.code, "envelope_host_rejected")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(page_url="http://www.google.com/maps")))
        self.assertEqual(ctx.exception.code, "envelope_host_rejected")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope("{" + ("a" * MAX_ENVELOPE_BYTES) + "}")
        self.assertEqual(ctx.exception.code, "envelope_too_large")

    def test_drops_secrets_and_pii_and_never_echoes_raw_text(self):
        env = make_envelope(
            cookie="SECRET_COOKIE=abc",
            token="SECRET_TOKEN=xyz",
            reviews=[
                make_review(
                    text=f"FICTIONAL_RAW_TEXT_{i} {_SAMPLE_TOPICS[i]}",
                    author="SECRET_AUTHOR",
                    avatar_url="https://example.invalid/avatar.png",
                    profile_url="https://example.invalid/profile",
                    subratings={"food": 5, "service": 4, "atmosphere": 5},
                )
                for i in range(20)
            ],
        )
        result = parse_review_envelope(json.dumps(env))
        dumped = json.dumps(result, ensure_ascii=False)
        for forbidden in ("SECRET_COOKIE", "SECRET_TOKEN", "SECRET_AUTHOR", "avatar.png", "FICTIONAL_RAW_TEXT"):
            self.assertNotIn(forbidden, dumped)
        self.assertFalse(result["raw_envelope_stored"])
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["deep_read_complete"])


class Aggregation(unittest.TestCase):
    def test_filters_low_signal_and_near_duplicate_reviews_like_other_platforms(self):
        reviews = [
            make_review(rating=5, text="好吃！非常推薦！"),  # stock praise
            make_review(rating=4, text="とても美味しかったです。また来たいです。"),  # stock praise (ja)
            make_review(rating=5, text=""),  # rating-only (score still counts)
            make_review(rating=5, text="カウンター席で季節のフルーツカクテルと特製カレーを楽しみました。"),
            make_review(rating=5, text="カウンター席で季節のフルーツカクテルと特製カレーを楽しみました！"),  # near-dup
        ]
        result = parse_review_envelope(json.dumps(make_envelope(reviews=reviews, completeness={"target": 4, "reached_end": True})))
        comp = result["completeness"]
        self.assertEqual(comp["duplicates_removed"], 1)
        self.assertEqual(comp["collected"], 4)
        self.assertEqual(comp["low_signal_count"], 3)
        self.assertEqual(comp["usable_text_count"], 1)
        # Rating-only and stock praise still count toward rating distribution.
        self.assertEqual(result["aggregates"]["rating_distribution"]["5"], 3)
        self.assertEqual(result["aggregates"]["rating_distribution"]["4"], 1)

    def test_deduplicates_and_caps_at_thirty(self):
        dup = make_review(rating=4, relative_time_text="1 週間前", text="同じ架空レビュー")
        reviews = [dup, dup] + [make_review(text=_SAMPLE_TOPICS[i]) for i in range(40)]
        result = parse_review_envelope(json.dumps(make_envelope(reviews=reviews)))
        self.assertEqual(result["completeness"]["duplicates_removed"], 1)
        self.assertEqual(result["completeness"]["collected"], MAX_REVIEWS)
        self.assertEqual(result["completeness"]["stop_reason"], "max_reached")

    def test_degrades_truncated_and_translated_without_original(self):
        reviews = [
            make_review(text="水果調酒很好喝", text_truncated=True, expanded=False),
            make_review(text="水果調酒很推薦", translated=True, original_text=""),
            make_review(
                text="翻譯內容",
                translated=True,
                original_text="フルーツカクテルとカレーが美味しい",
                subratings={"food": 5, "service": 3, "atmosphere": 4},
            ),
        ] + [make_review(text=_SAMPLE_TOPICS[i], relative_time_text="1 週間前") for i in range(17)]
        result = parse_review_envelope(json.dumps(make_envelope(reviews=reviews)))
        comp = result["completeness"]
        self.assertEqual(comp["truncated_unexpanded_count"], 1)
        self.assertEqual(comp["translated_without_original_count"], 1)
        self.assertEqual(comp["original_count"], 1)
        self.assertEqual(result["aggregates"]["subratings_avg"]["food"], {"avg": 5.0, "count": 1})
        self.assertEqual(result["aggregates"]["subratings_avg"]["service"], {"avg": 3.0, "count": 1})
        self.assertIn("recent_rating_avg", result["aggregates"])

    def test_failure_and_partial_states(self):
        signed_out = make_envelope(
            login_state="signed_out",
            reviews=[make_review(text=_SAMPLE_TOPICS[i]) for i in range(5)],
        )
        r_out = parse_review_envelope(json.dumps(signed_out))
        self.assertEqual(r_out["status"], "login_required")
        self.assertFalse(r_out["deep_read_complete"])

        partial = make_envelope(
            reviews=[make_review(text=_SAMPLE_TOPICS[i]) for i in range(10)],
            completeness={"target": 20, "reached_end": False},
        )
        r_partial = parse_review_envelope(json.dumps(partial))
        self.assertEqual(r_partial["status"], "partial")
        self.assertFalse(r_partial["deep_read_complete"])

        small_end = make_envelope(
            reviews=[make_review(text=_SAMPLE_TOPICS[i]) for i in range(8)],
            completeness={"target": 20, "reached_end": True},
        )
        r_end = parse_review_envelope(json.dumps(small_end))
        self.assertEqual(r_end["status"], "ok")
        self.assertEqual(r_end["completeness"]["stop_reason"], "reached_end")

        for state in ("login_declined", "blocked", "layout_changed"):
            res = parse_review_envelope(json.dumps(make_envelope(stop_reason=state, reviews=[])))
            self.assertEqual(res["status"], state)


class UnionAggregation(unittest.TestCase):
    def test_counts_recency_and_usable_without_mean_rating(self):
        from datetime import date
        items = [
            {"rating": 5, "published_at": "2026-12-01T00:00:00+00:00",
             "original_text": "架空の店で西瓜のカクテルと桃のカクテルを飲んだ。氷の削り方が丁寧だった。",
             "aspects": {"food": 5, "service": 4}},
            {"rating": 1, "published_at": "2024-01-01T00:00:00+00:00",
             "original_text": "架空の古い感想。席が狭くて落ち着かなかったし、会計も遅かった。",
             "aspects": {"food": 2}},
            {"rating": 5, "published_at": "2026-11-01T00:00:00+00:00",
             "original_text": "とても美味しかったです"},
        ]
        out = aggregate_union(items, today=date(2026, 12, 27))
        self.assertEqual(out["collected"], 3)
        self.assertEqual(out["within_6m"], 2)
        self.assertEqual(out["within_6m_usable"], 1)
        self.assertTrue(out["browser_rescue_needed"])
        self.assertNotIn("mean", json.dumps(out))
        self.assertEqual(out["subratings_avg"]["food"], {"avg": 3.5, "count": 2})
        self.assertEqual(out["original_text_count"], 3)
        self.assertEqual(out["translated_only_count"], 0)

    def test_disambiguates_ordinary_portion_and_tracks_translated_only(self):
        from datetime import date
        from tabetai.domain.dishes import extract_dishes
        self.assertEqual([d["name"] for d in extract_dishes(["おすすめ：普通盛り、人気メニュー：塩ラーメン"])], ["塩ラーメン"])
        self.assertEqual(extract_dishes(["ここが人気、それがおすすめ"]), [])
        items = [
            {"rating": 4, "published_at": "2026-12-10T00:00:00+00:00",
             "original_text": "架空ラーメンは普通盛りでも量が多く、麺は硬めにしてスープも濃厚だった。"},
            {"rating": 5, "published_at": "2026-12-08T00:00:00+00:00",
             "text": "Translated only review about a counter bar with seasonal fruit cocktails and ice carving."},
        ]
        out = aggregate_union(items, today=date(2026, 12, 27))
        self.assertEqual(out["ordinary_option_count"], 1)
        self.assertEqual(out["original_text_count"], 1)
        self.assertEqual(out["translated_only_count"], 1)
        self.assertEqual(out["script_counts"], {"ja": 1, "latin": 1})
        self.assertNotIn("普通盛り", json.dumps(out.get("dish_mentions") or [], ensure_ascii=False))

    def test_a_piece_of_a_sentence_is_not_a_dish(self):
        from tabetai.domain.dishes import extract_dishes
        for text in ("這次我點了必點的", "但我先從招牌開始", "這裡的兩大招牌", "品嚐了他們的招牌", "今次叫咗成枱招牌", "生日必吃", "海膽控必吃",
                     "西門町必吃", "使用招牌醬汁", "泰國菜好評", "カウンター人気"):
            self.assertEqual(extract_dishes([text]), [], text)
        for text, name in (("海膽丼必點", "海膽丼"), ("招牌：炭烤牛舌", "炭烤牛舌"), ("「和牛握壽司」おすすめ", "和牛握壽司"),
                           ("ハンバーグが人気", "ハンバーグ"), ("小籠包是必吃", "小籠包")):
            self.assertEqual([row["name"] for row in extract_dishes([text])], [name], text)

    def test_aggregate_union_counts_honor_mentions(self):
        from datetime import date
        items = [
            {"rating": 5, "published_at": "2026-12-10T00:00:00+00:00",
             "original_text": "架空の店はミシュラン掲載で、季節の魚と野菜の火入れが丁寧だった。"},
            {"rating": 5, "published_at": "2026-12-09T00:00:00+00:00",
             "original_text": "A fictional Michelin-listed counter with careful seafood and warm service."},
            {"rating": 4, "published_at": "2026-12-08T00:00:00+00:00",
             "original_text": "架空の店は百名店にも選ばれていて、麺とスープのバランスが良かった。"},
        ]
        out = aggregate_union(items, today=date(2026, 12, 27))
        self.assertEqual(out["honor_mentions"], {"michelin": 2, "tabelog_award": 1})

    def test_aggregate_union_weights_to_histogram(self):
        from datetime import date
        praise = ["魚の火入れ", "野菜の甘み", "出汁の香り", "肉の焼き加減", "米の炊き方"]
        complaints = [
            "予約したのに四十分も待たされて、料理が出る頃には疲れ切っていた。",
            "店員の態度が横柄で、質問してもまともに答えてくれなかった。",
            "席が狭くて隣の客と肘がぶつかり、落ち着いて食べられなかった。",
            "値段の割に量が少なく、帰りにコンビニでおにぎりを買った。",
            "味付けが濃すぎて水ばかり飲んでいた、素材の味が分からない。",
        ]
        items = (
            [{"rating": 5, "published_at": "2026-12-10T00:00:00+00:00",
              "original_text": f"架空の店はミシュラン掲載で{word}が素晴らしく印象に残った。"}
             for word in praise]
            + [{"rating": 1, "published_at": "2026-12-09T00:00:00+00:00",
                "original_text": text} for text in complaints]
        )
        out = aggregate_union(items, today=date(2026, 12, 27),
                              histogram={"5": 900, "4": 50, "3": 25, "2": 15, "1": 10})
        self.assertEqual(out["rating_sample"], {"5": 5, "1": 5})
        # Raw share would say 50% mention Michelin; weighted toward the
        # 90% five-star population (only 5/1-star strata are represented)
        # it is about 99%.
        self.assertAlmostEqual(out["weighted"]["honor_share"]["michelin"], 0.99, places=2)
        self.assertLess(out["weighted"]["effective_sample_size"], 10)

    def test_google_facts_settle_union_only_for_selected_urls(self):
        import os
        from unittest import mock
        from tabetai.application.integration.google_facts import GoogleFacts
        patcher = mock.patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        called = []

        def fake_search(query, around=None):
            return [{"name": "架空バー", "address": "架空市1-2-3", "telephone": "03-0000-0000",
                     "lat": 35.67, "lng": 139.76, "feature": "0x1:0x2",
                     "place_id": "p1", "url": "https://www.google.com/maps/search/?api=1&query=x",
                     "rating": 4.4, "reviews": 100}]

        def fake_union(feature, country=None):
            called.append((feature, country))
            return {
                "rating": 4.4,
                "reviews": 100,
                "histogram": {"5": 60, "4": 25, "3": 10, "2": 3, "1": 2},
                "union": {"calls": 8, "unique": 1, "target": 35, "rating_basis": "histogram_only"},
                "items": [{"rating": 5, "published_at": "2026-12-01T00:00:00+00:00",
                           "original_text": "架空バーの西瓜カクテルが印象的で氷も丁寧だった。",
                           "aspects": {"atmosphere": 5}}],
            }

        facts = GoogleFacts(fake_search, lambda f: [], union=fake_union)
        try:
            row = {"name": "架空バー", "url": "https://example.invalid/bar"}
            facts.start(row, {"address": "架空市1-2-3", "telephone": "03-0000-0000", "geo": {"lat": 35.67, "lng": 139.76}})
            facts.settle([row["url"]], 20.0)
            self.assertEqual(called, [])  # candidate phase never calls union
            facts.start_union(row["url"])  # may start before the card wait
            facts.settle_union([row["url"]], 20.0)
            self.assertEqual(called, [("0x1:0x2", "JP")])
            found = facts.of(row["url"])
            self.assertIn("review_union", found)
            self.assertFalse(found["review_union"]["raw_reviews_stored"])
            self.assertTrue(found["review_union"]["aggregates"]["browser_rescue_needed"])
            self.assertNotIn("印象的で", json.dumps(found, ensure_ascii=False))
        finally:
            facts.stop()

    def test_the_cards_never_wait_for_reviews_that_cannot_arrive(self):
        import threading
        import time
        from unittest import mock
        from tabetai.application.integration import google_facts
        place = {"name": "架空バー", "address": "架空市1-2-3", "telephone": "03-0000-0000", "lat": 35.67, "lng": 139.76,
                 "feature": "0x1:0x2", "place_id": "p1", "url": "https://www.google.com/maps", "rating": 4.4, "reviews": 100}
        row, info = {"name": "架空バー", "url": "https://example.invalid/bar"}, {
            "address": "架空市1-2-3", "telephone": "03-0000-0000", "geo": {"lat": 35.67, "lng": 139.76}}
        answer, asked = threading.Event(), []

        def reader(feature, country=None):
            asked.append(feature)
            answer.wait(5)
            return {"items": [], "union": {"unique": 0}}

        def facts(counts=None):
            made = google_facts.GoogleFacts(lambda *_a: [place], lambda f: [], union=reader, counts=counts)
            self.addCleanup(made.stop)
            made.start(row, info)
            made.settle([row["url"]], 2)
            return made
        with mock.patch.dict("os.environ", {"TABETAI_NO_CACHE": "1"}):
            late = facts()
            late.start_union(row["url"])
            begun = time.monotonic()
            late.settle_union([row["url"]], 2)
            self.assertLess(time.monotonic() - begun, 1)
            # One that was asked for early enough is waited for.
            late._asked["0x1:0x2"] = time.monotonic() - google_facts.NEWEST_S
            threading.Timer(0.4, answer.set).start()
            late.settle_union([row["url"]], 3)
            self.assertIn("review_union", late.of(row["url"]))
            self.assertEqual(1, len(asked))
            kept = facts(mock.Mock(read_json=lambda feature: {"union": {"unique": 9}}))
            kept.start_union(row["url"], read=False)
            kept.settle_union([row["url"]], 2)
            self.assertEqual(9, kept.of(row["url"])["review_union"]["union"]["unique"])
            self.assertEqual(1, len(asked))  # nothing was sent

    def test_reviews_not_yet_asked_for_are_waited_for_when_time_is_left(self):
        import time
        from unittest import mock
        from tabetai.application.integration import google_facts
        place = {"name": "架空バー", "address": "架空市1-2-3", "telephone": "03-0000-0000", "lat": 35.67, "lng": 139.76,
                 "feature": "0x1:0x2", "place_id": "p1", "url": "https://www.google.com/maps", "rating": 4.4, "reviews": 100}
        row = {"name": "架空バー", "url": "https://example.invalid/bar"}
        slow_disk = mock.Mock()
        slow_disk.read_json.side_effect = lambda feature: time.sleep(0.2)  # holds the request back past KEPT_S
        with mock.patch.object(google_facts, "KEPT_S", 0.01), mock.patch.object(google_facts, "_record_yield"):
            facts = google_facts.GoogleFacts(lambda *_a: [place], lambda f: [], counts=slow_disk,
                                             union=lambda feature, country=None: {"items": [], "union": {"unique": 1}})
            self.addCleanup(facts.stop)
            facts.start(row, {"address": place["address"], "telephone": place["telephone"],
                              "geo": {"lat": 35.67, "lng": 139.76}})
            facts.settle([row["url"]], 5)
            facts.start_union(row["url"])
            facts.settle_union([row["url"]], 10)
            self.assertIn("review_union", facts.of(row["url"]))

    def test_counts_are_kept_only_when_whole(self):
        import tempfile
        from unittest import mock
        from tabetai.application.integration.google_facts import GoogleFacts
        histogram = {"5": 1, "4": 0, "3": 0, "2": 0, "1": 0}
        item = {"review_id": "r", "rating": 5}
        whole = {"items": [item], "histogram": histogram, "union": {}}
        partial = [{"items": [], "histogram": histogram, "union": {}}, {"items": [item], "union": {}},
                   {**whole, "union": {"variants": [{"sort": "lowest", "language": "ja", "new": 0, "failed": True}]}}]
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(
                "os.environ", {"TABETAI_CACHE_DIR": folder, "TABETAI_NO_CACHE": ""}):
            def reads(answer):
                calls = []
                facts = GoogleFacts(None, None, union=lambda f, country=None: calls.append(f) or answer,
                                    counts=DiskCache("google-counts"))
                self.addCleanup(facts.stop)
                facts._read_union("0x1:0x2")
                return len(calls)
            for answer in partial:
                self.assertEqual(reads(answer), 1)
            self.assertEqual([reads(whole), reads(whole)], [1, 0])

    def test_union_can_start_before_the_place_match_finishes(self):
        import os
        import time
        from unittest import mock
        from tabetai.application.integration.google_facts import GoogleFacts
        patcher = mock.patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        called = []

        def slow_search(query, around=None):
            time.sleep(0.1)
            return [{"name": "架空バー", "address": "架空市1-2-3", "telephone": "03-0000-0000",
                     "lat": 35.67, "lng": 139.76, "feature": "0x1:0x2",
                     "place_id": "p1", "url": "https://www.google.com/maps/search/?api=1&query=x",
                     "rating": 4.4, "reviews": 100}]

        def fake_union(feature, country=None):
            called.append(feature)
            return {"union": {"calls": 1, "unique": 0}, "items": []}

        facts = GoogleFacts(slow_search, lambda f: [], union=fake_union)
        try:
            row = {"name": "架空バー", "url": "https://example.invalid/bar"}
            facts.start(row, {"address": "架空市1-2-3", "telephone": "03-0000-0000",
                              "geo": {"lat": 35.67, "lng": 139.76}})
            facts.start_union(row["url"])
            facts.settle_union([row["url"]], 2.0)
            self.assertEqual(called, ["0x1:0x2"])
        finally:
            facts.stop()

    def test_union_aggregates_are_cached_without_raw_reviews(self):
        import os
        import tempfile
        from unittest import mock
        from tabetai.application.integration import google_facts

        calls = []

        def reader(feature, country=None):
            calls.append(feature)
            return {"histogram": {"5": 1, "4": 0, "3": 0, "2": 0, "1": 0},
                    "union": {"calls": 9, "unique": 1,
                              "variants": [{"sort": "relevant", "language": "en", "new": 5}]},
                    "items": [{"rating": 5, "published_at": "2026-12-01T00:00:00+00:00",
                               "original_text": "架空の店の感想で十分な長さがある文章です。"}]}

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp, "TABETAI_NO_CACHE": "0"}):
                facts = google_facts.GoogleFacts(None, None, union=reader, counts=DiskCache("google-counts"))
                try:
                    first = facts._read_union("0x1:0x2", "JP")
                    second = facts._read_union("0x1:0x2", "JP")
                finally:
                    facts.stop()
                self.assertEqual(calls, ["0x1:0x2"])
                self.assertEqual(first, second)
                cached = open(os.path.join(
                    tmp, "google-counts",
                    os.listdir(os.path.join(tmp, "google-counts"))[0]), encoding="utf-8").read()
                self.assertNotIn("架空の店の感想", cached)
                self.assertTrue(os.path.exists(os.path.join(tmp, "google-union-yield.jsonl")))

    def test_text_request_and_task_include_tabelog_mentions_and_google_union(self):
        from datetime import date
        from tabetai.application.host.card_assist import text_request, text_task
        from tabetai.domain.reviews import digest
        notes = [
            "カウンターで一人でも入りやすいし、券売機の操作も分かりやすかった。",
            "平日の昼時に伺ったが回転が早く、提供までの待ち時間は短かった。",
            "スープは透き通っていて塩角がなく、最後まで飽きずに飲める味だった。",
            "チャーシューは低温調理で柔らかく、メンマの食感もアクセントになる。",
            "麺は細麺ストレートで喉越しがよく、柚子の香りがふわっと広がる。",
            "味玉の半熟具合がちょうどよく、海苔の風味もよく合っていた。",
            "卓上の胡椒を途中で少し足すと、全体の輪郭がさらに引き締まる。",
            "店員さんの挨拶が明るく、席の案内もとても丁寧で気持ちよかった。",
            "女性客やカップルも多く、落ち着いた照明で清潔感のある店内だった。",
            "駅出口から徒歩三分ほどで迷わず着けて、雨の日でも行きやすい。",
            "並盛りでも満足感があり、次回は夜限定のつけ麺も試してみたい。",
            "開店直後は空いていたが、帰る頃には外に数人の列ができていた。",
        ]
        items = [
            {"visit": "2026/12", "rating": 4.0, "title": "看板",
             "excerpt": f"塩ラーメンが看板メニュー。{note}"}
            for note in notes
        ]
        samples, basis = digest(items, date(2026, 12, 27))
        self.assertEqual(basis["mentions_of"], 12)
        self.assertTrue(basis["mentions"])
        row = {"name": "架空亭", "url": "https://example.invalid/1"}
        info = {
            "reviews_recent": samples,
            "review_basis": basis,
            "google": {
                "rating": 4.5,
                "histogram": {"5": 80, "4": 10, "3": 5, "2": 3, "1": 2},
                "review_union": {
                    "union": {"rating_basis": "histogram_only"},
                    "aggregates": {
                        "collected": 32,
                        "usable_text_count": 28,
                        "within_6m": 8,
                        "within_6m_usable": 5,
                        "browser_rescue_needed": True,
                        "dish_mentions": [{"name": "西瓜調酒", "mentions": 11, "strength": 1, "score": 7.47}],
                    },
                },
            },
        }
        req = text_request([(row, info, None)], [], "zh-TW")
        place = req["summaries"]["1"]
        self.assertEqual(place["basis"]["mentions_of"], 12)
        self.assertEqual(place["google_union"]["usable_text_count"], 28)
        self.assertTrue(place["google_union"]["browser_rescue_needed"])
        task = text_task(req)
        self.assertIn("google_union", task)
        self.assertIn("mentions_of", task)
        self.assertIn("普通盛り", task)


class CliAndStrings(unittest.TestCase):
    def test_cli_google_reviews_envelope_stdin(self):
        payload = json.dumps(make_envelope())
        buf = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(payload)), redirect_stdout(buf):
            cli.main(["google-reviews", "--envelope-stdin", "--target", "20"])
        out = json.loads(buf.getvalue())
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["completeness"]["collected"], 20)
        self.assertFalse(out["raw_envelope_stored"])

    def test_six_language_prompts_have_no_technical_jargon(self):
        strings = json.loads((ROOT / "src/tabetai/localization/locale/strings.json").read_text(encoding="utf-8"))
        for lang in ("zh-TW", "zh-CN", "en", "ja", "ko", "es"):
            pack = strings["I18N"][lang]
            for key in ("google_reviews_login_prompt", "google_reviews_login_yes", "google_reviews_login_no", "google_reviews_read_note"):
                val = pack.get(key, "")
                self.assertTrue(val, f"missing {key} for {lang}")
                for jargon in ("cookie", "session", "connector", "api", "crawler", "爬蟲", "爬虫"):
                    self.assertNotIn(jargon, val.lower())

    def test_card_counts_the_newest_reviews_and_names_topics(self):
        import argparse
        from tabetai.localization.i18n import I18N
        from tabetai.presentation.muse.recommendation import _render_card

        def card(sample, stars, lang="zh-TW", every=None):
            google = {"url": "https://www.google.com/maps/search/?api=1&query=x", "rating": 4.5, "reviews": 386, "histogram": every,
                      "topics": [{"label": "調酒<", "count": 86}, {"label": "水果", "count": 28}],
                      "review_union": {"union": {"sample": sample}, "aggregates": {"rating_sample": stars}}}
            args = argparse.Namespace(lang=lang, date=None, time=None, people=None, budget=None, meal="dinner")
            row = {"name": "架空亭", "url": "https://example.invalid/", "rating": 3.61, "reviews": 120}
            return _render_card(1, row, {"google": google}, None, args, "", None, [])

        html = card("newest", {"5": 20, "4": 5, "1": 3})
        self.assertIn("最近 28 則 Google 評論中，25 則給 4 星以上", html)
        self.assertIn("調酒&lt; 86 · 水果 28", html)
        unnamed = {"url": "https://www.google.com/maps/search/?api=1&query=x", "rating": 4.5, "reviews": 386,
                   "histogram": {"5": 249, "4": 94, "3": 23, "2": 9, "1": 11},
                   "dish_mentions": [{"name": "おでん", "mentions": 2}]}
        args = argparse.Namespace(lang="zh-TW", date=None, time=None, people=None, budget=None, meal="dinner")
        fallback = _render_card(1, {"name": "架空亭", "url": "https://example.invalid/", "rating": 3.61, "reviews": 120},
                                {"google": unnamed}, None, args, "", None, [])
        self.assertIn("關東煮", fallback)
        # Too few, or picked by extreme sorts: such a count says nothing about recent visits.
        self.assertNotIn("25 則", card("extreme_sorts_language_subsets", {"5": 20, "4": 5, "1": 3}))
        self.assertNotIn("Google 評論中", card("newest", {"5": 9}))
        every = {"5": 249, "4": 94, "3": 23, "2": 9, "1": 11}
        html = card("newest", {"5": 9}, every=every)
        self.assertIn(">89% 好評<", html)
        self.assertNotIn("Google 全部", html)  # said once, beside the rating
        abroad = _render_card(1, {"name": "架空亭", "url": "https://example.invalid/", "provider": "google_maps", "rating": 4.5, "reviews": 386},
                              {"google": {"rating": 4.5, "reviews": 386, "histogram": every}}, None, args, "", None, [])
        self.assertIn("Google 全部 386 則評論中，89% 給 4 星以上", abroad)
        self.assertIn(">99% 好評<", card(None, {}, every={"5": 999, "1": 1}))
        self.assertIn("Google 目前只有 2 則評論", card("newest", {"5": 2}, every={"5": 1, "4": 1}))
        for lang in I18N:
            self.assertNotIn("google_newest", card("newest", {"5": 20}, lang))

    def test_only_food_and_drink_topics_are_named_in_our_words(self):
        from tabetai.localization.food_topics import _WORDS, food_topics

        found = [{"label": label, "count": count} for label, count in
                 (("劇場", 15), ("キムチ", 13), ("ホルモン", 11), ("ウニ", 9), ("雲丹", 8), ("階段", 7))]
        self.assertEqual([(t["label"], t["count"]) for t in food_topics(found, "zh-TW")], [("泡菜", 13), ("烤內臟", 11), ("海膽", 9)])
        self.assertEqual([t["label"] for t in food_topics(found, "zh-CN")], ["泡菜", "烤内脏", "海胆"])
        self.assertEqual([t["label"] for t in food_topics(found, "en")], ["kimchi", "offal", "sea urchin"])
        self.assertEqual([t["label"] for t in food_topics(found, "ja")], ["キムチ", "ホルモン", "ウニ"])
        words = [word for line in _WORDS.strip().splitlines() for word in line.split("|")[0].split(",")]
        self.assertEqual(len(words), len(set(words)))
        self.assertEqual(food_topics([{"label": "屋台", "count": 14}], "ko"), [])
        oden = food_topics([{"label": "おでん", "count": 6}, {"label": "階段", "count": 4}], "zh-TW")
        self.assertEqual([(t["label"], t["count"]) for t in oden], [("關東煮", 6)])
        tonkatsu = food_topics([{"label": "とんかつ", "count": 5}, {"label": "ランチ", "count": 9}], "zh-TW")
        self.assertEqual([(t["label"], t["count"]) for t in tonkatsu], [("炸豬排", 5)])

    def test_the_distribution_arrives_without_the_newest_reviews(self):
        from tabetai.application.integration.google_facts import GoogleFacts

        def search(query, around=None):
            return [{"name": "架空バー", "address": "架空市1-2-3", "telephone": "03-0000-0000", "lat": 35.67, "lng": 139.76,
                     "feature": "0x1:0x2", "place_id": "p1", "url": "https://www.google.com/maps/", "rating": 4.4, "reviews": 100}]

        facts = GoogleFacts(search, lambda feature: [], stars=lambda feature: {"histogram": {"5": 100}, "topics": [{"label": "調酒", "count": 3}]})
        self.addCleanup(facts.stop)
        facts.start({"name": "架空バー", "url": "u"}, {"address": "架空市1-2-3", "telephone": "03-0000-0000", "geo": {"lat": 35.67, "lng": 139.76}})
        facts.settle(["u"], 2)
        self.assertEqual((facts.of("u")["histogram"], facts.of("u")["topics"][0]["label"]), ({"5": 100}, "調酒"))

    def test_the_leading_places_are_counted_while_the_host_chooses(self):
        import argparse
        from tabetai.application.host import card_assist
        from tabetai.domain.regional import FoodIntent
        from tabetai.storage.food_catalog import food_catalog

        events = []

        class Google:
            def of(self, url):
                return None

            def start(self, row, info):
                events.append(("place", row["url"]))

            def start_union(self, url, read=True, ahead=False):
                events.append(("counts", url))

        class Exchange:
            def publish(self, name, data):
                events.append((name, None))

            def receive(self, name, limit):
                events.append((name, None))
                raise ValueError("stop here")

        items = [({"url": u, "name": u, "id": u}, {}, None, None, 1.0, [], 0, 0, None, []) for u in ("a", "b", "c")]
        args = argparse.Namespace(limit=2, lang="zh-TW", area="銀座", budget=None, meal="dinner", date=None, time=None,
                                  people=2, dish=None, wish=None)
        with self.assertRaisesRegex(ValueError, "stop here"):
            card_assist.combined_choice(items, 2, FoodIntent("sushi", *food_catalog()[:2], {}), Exchange(), args, "zh-TW", google=Google())
        self.assertEqual(events, [("decision", None), ("place", "a"), ("counts", "a"), ("place", "b"), ("counts", "b"),
                                  ("place", "c"), ("counts", "c"), ("reply", None)])

    def test_card_shows_google_review_read_note_only_when_deep_read_complete(self):
        import argparse
        from tabetai.presentation.muse.recommendation import _render_card

        row = {"name": "架空亭", "url": "https://example.invalid/", "rating": 3.61, "reviews": 120}
        args = argparse.Namespace(lang="zh-TW", date=None, time=None, people=None, budget=None, meal="dinner")
        base_google = {
            "url": "https://www.google.com/maps/search/?api=1&query=x",
            "rating": 4.5,
            "reviews": 386,
        }
        deep = {**base_google, "deep_read_complete": True, "completeness": {"collected": 28}}
        html_deep = _render_card(1, row, {"google": deep}, None, args, "", None, [])
        self.assertIn("參考最近 28 則 Google 評論", html_deep)
        html_basic = _render_card(1, row, {"google": {**base_google, "deep_read_complete": False}}, None, args, "", None, [])
        self.assertNotIn("參考最近", html_basic)


if __name__ == "__main__":
    unittest.main()
