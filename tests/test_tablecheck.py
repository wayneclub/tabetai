import argparse
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli
from tabetai.application.integration.venue_lookup import confirmed_match
from tabetai.application.search import availability
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import tablecheck

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tablecheck"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _words(ja, zh=None):
    return [{"locale": "ja", "translation": ja}] + ([{"locale": "zh-TW", "translation": zh}] if zh else [])


def _shop_page(**menu):
    """The state a public shop page carries, with made-up values."""
    item = {"id": "m1", "name_translations": _words("ランチ会席「見本」", "午餐會席「樣本」"), "price": "6000.0",
            "description_translations": _words("【前菜】\n蟹の豆腐", "【前菜】\n松葉蟹豆腐"),
            "fine_print_translations": _words("前日の取消は50%", "前一天取消收取50%"),
            "image_urls": {"md": "https://cdn1.tablecheck.com/menu_items/m1/images/md/a.jpg"},
            "menu_type": "main", "is_active": True, "is_hidden": False, "meals": ["lunch"], "payment_type": "prepay_required"}
    shop = {"slug": "sample", "name_translations": [{"locale": "en", "translation": "Sample"}, *_words("見本 本店")],
            "phone": "+81300000000", "phone_natl": "03-0000-0000", "cuisines": ["shabu-shabu", "vegetarian"],
            "tags": ["private", "smoking"], "budget_lunch_avg": "6000.0", "budget_dinner_avg": "12500.0",
            "address": {"region": "東京都", "city": "港区", "street": "見本1-2-3 ", "street2": "見本ビル 1F"},
            "alt_address": {"region": "Tokyo", "city": "Minato-ku, ", "street": "1-2-3 Sample"},
            "geocode": {"lat": 35.66, "lon": 139.72}, "booking_page_mode": "v2",
            "content_body_translations": _words("全席個室です。", "全部是包廂。"),
            "search_image": "https://cdn3.tablecheck.com/images/p1/images/md/a.jpg",
            "stations": [{"name_translations": _words("見本駅"), "distance": 651.85}]}
    photos = [{"thumbnail": f"https://cdn{n}.tablecheck.com/images/p{n}/images/md/a.jpg",
               "original": f"https://cdn{n}.tablecheck.com/images/p{n}/images/original/a.jpg"} for n in (1, 2)]
    hidden = {**item, "id": "m2", "is_hidden": True}
    ended = {**item, "id": "m3", "max_time_cutoff_at": "2020-01-01T00:00:00.000+09:00"}
    state = {"mutations": [], "queries": [
        {"queryKey": ["venue", "sample", "zh-TW"], "state": {"data": {"shops": [shop]}}},
        {"queryKey": ["gallery", "sample", "zh-TW"], "state": {"data": {"pages": [{"images": photos}]}}},
        {"queryKey": ["menuItems", "sample", "zh-TW"], "state": {"data": {"menu_items": [{**item, **menu}, hidden, ended]}}}]}
    return f"<html><script>window.__REACT_QUERY_STATE__={json.dumps(state, ensure_ascii=False)};</script></html>"


NEW_BOOKING_PAGE = '<title>Sample - TableCheck</title><script>{"booking_page_mode":"v2"}</script>'


class ShopPageTest(unittest.TestCase):
    URL = "https://www.tablecheck.com/zh-TW/shops/sample"

    def catalog(self, page):
        self.asked = []
        return tablecheck.TableCheckCatalog(
            api_key="", web_fetch_fn=lambda url, timeout=25.0: self.asked.append(url) or page)

    def test_the_shop_pages_phone_proves_a_similar_name(self):
        row = {"name": "見本 本店", "url": self.URL, "geo": {"lat": 35.66, "lng": 139.72}}
        target = {"name": "日本料理 見本", "geo": {"lat": 35.661, "lng": 139.72}, "telephone": "03-0000-0000"}
        catalog = self.catalog(_shop_page())
        found = confirmed_match(target, [row], catalog, "tw", identity_limit=5)
        self.assertEqual((found["url"], found["telephone"]), (self.URL, "03-0000-0000"))
        self.assertEqual(len(self.asked), 1)
        other = {**target, "telephone": "03-1111-1111"}
        self.assertIsNone(confirmed_match(other, [row], catalog, "tw", identity_limit=5))

    def test_a_first_batch_reads_no_shop_page_to_prove_a_match(self):
        row = {"name": "見本 本店", "url": self.URL, "geo": {"lat": 35.66, "lng": 139.72}}
        target = {"name": "日本料理 見本", "geo": row["geo"], "telephone": "03-0000-0000"}
        catalog = self.catalog(_shop_page())
        self.assertIsNone(confirmed_match(target, [row], catalog, "tw", identity_limit=1, missing_geo_only=True))
        self.assertEqual(self.asked, [])

    def test_a_first_batch_reads_one_page_when_only_the_phone_can_settle_an_equal_name(self):
        row = {"name": "見本", "url": self.URL, "geo": {"lat": 35.66, "lng": 139.72}}
        target = {"name": "見本／ホテル東京", "geo": {"lat": 35.6607, "lng": 139.72}, "telephone": "03-0000-0000"}

        def match(target, *rows):
            catalog = self.catalog(_shop_page())
            return confirmed_match(target, rows, catalog, "tw", identity_limit=1, missing_geo_only=True), len(self.asked)
        found, reads = match(target, row, {**row, "url": self.URL + "2"})
        self.assertEqual((found["url"], reads), (self.URL, 1))
        self.assertEqual(match({**target, "telephone": "03-1111-1111"}, row), (None, 1))
        self.assertEqual(match({**target, "telephone": None}, row), (None, 0))
        self.assertEqual(match({**target, "geo": {"lat": 35.67, "lng": 139.72}}, row), (None, 0))

    def test_detail_reads_the_shop_page_in_one_request(self):
        info = self.catalog(_shop_page()).detail(self.URL, "tw")
        self.assertEqual(self.asked, ["https://www.tablecheck.com/zh-TW/sample"])
        self.assertEqual((info["name"], info["telephone"]), ("見本 本店", "03-0000-0000"))
        self.assertEqual(info["address"], "東京都港区見本1-2-3 見本ビル 1F")
        self.assertEqual((info["access"], info["cuisine"]), ("見本駅 652m", "しゃぶしゃぶ / ベジタリアン"))
        self.assertEqual((info["budget_lunch"], info["budget_dinner"]), ("JPY 6,000", "JPY 12,500"))
        self.assertEqual((info["description"], info["geo"]), ("全部是包廂。", {"lat": 35.66, "lng": 139.72}))
        self.assertEqual(info["url"], self.URL)
        self.assertIn("個室", info["remarks"])
        self.assertIn("喫煙可", info["remarks"])
        self.assertEqual([p.split("%2Fimages%2F")[1] for p in info["hero_photo_urls"]], ["p1", "p2"])  # none twice
        # The size the site shows: five originals do not fit into one card.
        self.assertTrue(all("image.cdn.tablecheck.com/unsafe/full-fit-in/720x420/" in p for p in info["hero_photo_urls"]))
        self.assertIsNone(info["rating"])

    def test_a_course_keeps_its_name_dishes_and_terms(self):
        course, = self.catalog(_shop_page()).detail(self.URL, "tw")["courses"]  # hidden and ended ones are left out
        self.assertEqual((course["name"], course["meal"], course["price_jpy"]), ("ランチ会席「見本」", "lunch", 6000))
        self.assertEqual((course["summary"], course["summary_original"]), ("【前菜】\n松葉蟹豆腐", "【前菜】\n蟹の豆腐"))
        self.assertEqual((course["rule"], course["requires_card"]), ("前一天取消收取50%", True))
        self.assertTrue(course["photo_url"].endswith("%2Fm1%2Fimages%2Fmd%2Fa.jpg"))
        self.assertIsNone(self.catalog(_shop_page(meals=["lunch", "dinner"])).detail(self.URL)["courses"][0]["meal"])

    def test_a_page_without_that_state_falls_back_to_the_booking_page(self):
        info = self.catalog(TableCheckPublicWebTest.RESERVE_HTML).detail(self.URL, "tw")
        self.assertEqual((len(self.asked), len(info["courses"])), (2, 1))

    def test_seats_a_page_does_not_show_are_not_called_none(self):
        catalog = self.catalog(NEW_BOOKING_PAGE)
        with self.assertRaises(ValueError) as error:
            catalog.availability_slots({"id": "sample"}, "2099-01-05", 2)
        self.assertEqual(error.exception.payload["reason"], "times_not_shown")
        asked = argparse.Namespace(url=self.URL, id=None, name="Sample", area=None, date="2099-01-05", time="19:00",
                                   people=2, days=1, locale="tw", plan_id=None)
        found = availability.vacancy(asked, catalog=catalog)
        self.assertEqual((found["availability_status"], found["availability_reason"]), ("unknown", "times_not_shown"))
        check = tablecheck.booking_check(asked, catalog=catalog)
        self.assertEqual((check["slot_available"], check["times_status"]), (None, "times_not_shown"))
        self.assertIn("/reserve", check["form_url"])

    def test_the_shops_own_rules_reach_the_final_confirmation(self):
        asked = argparse.Namespace(url=self.URL, id=None, name="Sample", area=None, date="2099-01-05", time="19:00",
                                   people=2, days=1, locale="tw", plan_id=None)
        notice = ('<div class="reserveform-bookingpolicy-text">▶24小時內取消，每位收取10,000日元。\n<br/>'
                  '<br/>▶請見<a href="https://example.com">官網</a> &amp; 電話</div>')
        block = ('<div class="menu-item-data" data-id="m2" data-name="Dinner"></div><div class="menu-item-small-block '
                 'menu-item-fine-print"><div class="label menu-item-small-label">利用条件</div> ※2名様から\n<br/>※前日まで</div>')
        form = tablecheck.booking_check(
            asked, catalog=self.catalog(TableCheckPublicWebTest.RESERVE_HTML + notice + block))["form"]
        self.assertEqual(form["house_rules"], "▶24小時內取消，每位收取10,000日元。\n▶請見官網 & 電話")
        self.assertIsNone(form["cancel_policy"])
        self.assertEqual([p["rule"] for p in form["plans"]], ["※2名様から ※前日まで"])  # the lunch course is not for 19:00

        page = NEW_BOOKING_PAGE + json.dumps({
            "voucher_cancel_policy_translations": [{"locale": "ja", "translation": "券"}],
            "booking_policy_translations": [{"locale": "en", "translation": "Rules"}, {"locale": "ja", "translation": "<b>規約</b>"}],
            "cancel_policy_translations": [{"locale": "ja", "translation": "前日50％\r\n当日100％"}]})
        form = tablecheck.booking_check(asked, catalog=self.catalog(page))["form"]
        self.assertEqual((form["house_rules"], form["cancel_policy"]), ("規約", "前日50％\n当日100％"))
        form = tablecheck.booking_check(asked, catalog=self.catalog(NEW_BOOKING_PAGE))["form"]
        self.assertEqual((form["house_rules"], form["cancel_policy"]), (None, None))

    def test_v2_page_reads_slots_from_availability_v5_grid(self):
        sent = []

        def fake_grid(payload, timeout=25.0):
            sent.append(payload)
            return {
                "availability_grid": {
                    "code": "success",
                    "data": [
                        {"t": "2099-01-05T09:30:00Z", "a": True},
                        {"t": "2099-01-05T10:00:00Z", "a": True},
                        {"t": "2099-01-05T10:30:00Z", "a": False},
                    ],
                }
            }

        catalog = tablecheck.TableCheckCatalog(
            api_key="",
            web_fetch_fn=lambda url, timeout=25.0: NEW_BOOKING_PAGE,
            grid_fn=fake_grid,
        )
        self.assertEqual(catalog.availability_slots({"id": "sample"}, "2099-01-05", 2), ["18:30", "19:00"])
        self.assertEqual([p["start_at"] for p in sent], ["2099-01-05T12:00:00+09:00", "2099-01-05T19:00:00+09:00"])

        sent.clear()
        asked = argparse.Namespace(url=self.URL, id=None, name="Sample", area=None, date="2099-01-05", time="19:00",
                                   people=2, days=1, locale="tw", plan_id=None)
        check = tablecheck.booking_check(asked, catalog=catalog)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["start_at"], "2099-01-05T19:00:00+09:00")
        self.assertEqual((check["slot_available"], check["times_status"], check["times_source"]),
                         (True, "shown", "availability_v5_grid"))
        self.assertEqual([s["time"] for s in check["slots"]], ["18:30", "19:00"])

        # Empty grid stays unconfirmed even when plan_id is set (never falsely report sold out).
        empty_cat = tablecheck.TableCheckCatalog(
            api_key="",
            web_fetch_fn=lambda url, timeout=25.0: NEW_BOOKING_PAGE,
            grid_fn=lambda payload, timeout=25.0: {"availability_grid": {"code": "success", "data": []}},
        )
        empty_check = tablecheck.booking_check(asked, catalog=empty_cat)
        self.assertEqual((empty_check["slot_available"], empty_check["times_status"]), (None, "times_not_shown"))
        with_plan = argparse.Namespace(**{**vars(asked), "plan_id": "m1"})
        empty_plan_check = tablecheck.booking_check(with_plan, catalog=empty_cat)
        self.assertEqual((empty_plan_check["slot_available"], empty_plan_check["times_status"]), (None, "times_not_shown"))

        # service_category_ids embedded in v2 reserve HTML are forwarded to the grid request.
        v2_with_sc = (
            '<title>Sample - TableCheck</title><script>'
            '{"booking_page_mode":"v2","service_categories":['
            '{"id":"sc1","name_translations":[{"translation":"Counter","locale":"en"}]},'
            '{"id":"sc2","name_translations":[{"translation":"Table","locale":"en"}]}'
            ']}</script>'
        )
        sc_sent = []
        sc_cat = tablecheck.TableCheckCatalog(
            api_key="",
            web_fetch_fn=lambda url, timeout=25.0: v2_with_sc,
            grid_fn=lambda payload, timeout=25.0: sc_sent.append(payload) or {
                "availability_grid": {"code": "success", "data": [{"t": "2099-01-05T10:00:00Z", "a": True, "sc": "sc1"}]}
            },
        )
        sc_check = tablecheck.booking_check(asked, catalog=sc_cat)
        self.assertEqual(sc_sent[0]["service_category_ids"], ["sc1", "sc2"])
        self.assertEqual((sc_check["slot_available"], sc_check["times_status"]), (True, "shown"))

        # HTTP 403/429 refusal from grid propagates instead of being swallowed.
        def refused(payload, timeout=25.0):
            raise tablecheck.TableCheckAPIError("refused", status=429)

        refused_cat = tablecheck.TableCheckCatalog(
            api_key="",
            web_fetch_fn=lambda url, timeout=25.0: NEW_BOOKING_PAGE,
            grid_fn=refused,
        )
        with self.assertRaises(tablecheck.TableCheckAPIError):
            refused_cat.availability_slots({"id": "sample"}, "2099-01-05", 2)


class CombinedListingTest(unittest.TestCase):
    def hit(self, slug, lat, ja):
        return {"fields": {"slug": slug, "names": {"en": slug, "ja": ja}, "cuisines": ["ramen"],
                           "location": {"lat": lat, "lng": 139.777}}}

    def test_a_station_lists_only_places_in_walking_distance_under_their_own_name(self):
        asked = []

        def reply(url, *_):
            asked.append(url)
            return {"root": {"children": [self.hit("near", 35.713, "山田屋"), self.hit("far", 35.75, "川島")]}}
        rows = tablecheck.TableCheckCatalog(request_fn=reply).listing(
            SearchQuery(area="上野", genre="ramen", vacancy_date="2027-01-05"))
        self.assertEqual([r["name"] for r in rows], ["山田屋"])
        self.assertEqual(len(asked), 1)  # a date never adds seat checks

    def test_a_list_row_carries_what_the_reply_already_says(self):
        hit = self.hit("near", 35.713, "山田屋")
        hit["fields"].update(
            image="https://cdn1.tablecheck.com/images/a/images/lg/1.jpg", photos=["https://cdn0.tablecheck.com/images/b/images/lg/2.jpg"],
            cuisines=["shabu_shabu", "japanese"], features=["quiet"], seating_options=[{"key": "private_room"}],
            address={"ja": "東京都, 台東区, 上野1-2-3 "}, headlines={"zh-TW": "包廂餐廳"}, smoking=["smoking"],
            nearest_station={"names": {"ja": "上野"}, "location": {"lat": 35.7138, "lng": 139.777}})
        row, = tablecheck.TableCheckCatalog(request_fn=lambda *_: {"root": {"children": [hit]}}).listing(
            SearchQuery(area="上野", genre="shabu"))
        self.assertEqual(len(row["hero_photo_urls"]), 2)
        self.assertEqual((row["area_genre"], row["address"]), ("しゃぶしゃぶ / 和食", "東京都台東区上野1-2-3"))
        self.assertEqual((row["description"], row["access"]), ("包廂餐廳", "上野駅 89m"))
        self.assertIn("個室", row["remarks"])

    def test_a_page_with_attributes_on_its_title_is_read(self):
        info = tablecheck.parse_reserve_detail(
            '<title lang="zh-TW">Sample Shop - TableCheck</title>'
            '<meta name="og:image" content="https://cdn0.tablecheck.com/a.jpg" />', "sample")
        self.assertEqual((info["name"], info["hero_photo_urls"]), ("Sample Shop", ["https://cdn0.tablecheck.com/a.jpg"]))


class TableCheckUrlTest(unittest.TestCase):
    def test_extracts_slug_and_builds_web_booking_handoff(self):
        url = "https://www.tablecheck.com/en/shops/fixture-ginza-sushi/reserve?num_people=4"
        self.assertTrue(tablecheck.is_tablecheck_url(url))
        self.assertEqual(tablecheck.shop_slug(url), "fixture-ginza-sushi")
        self.assertEqual(
            tablecheck.booking_url(url, "tw", date="2026-12-25", time="19:00", people=2),
            "https://www.tablecheck.com/zh-TW/shops/fixture-ginza-sushi/reserve"
            "?start_date=2026-12-25&start_time=19%3A00&num_people=2",
        )

    def test_rejects_non_tablecheck_or_insecure_urls(self):
        self.assertFalse(tablecheck.is_tablecheck_url("http://www.tablecheck.com/en/shops/demo"))
        self.assertFalse(tablecheck.is_tablecheck_url("https://evil.example/en/shops/demo"))
        self.assertFalse(tablecheck.is_tablecheck_url("https://user:pass@www.tablecheck.com/en/shops/demo"))
        self.assertIsNone(tablecheck.shop_slug("https://tabelog.com/en/tokyo/A1301/A130101/13000001/"))


class TableCheckUnsupportedWithoutCredentialsTest(unittest.TestCase):
    def test_search_and_detail_report_unsupported_without_api_key(self):
        with patch.dict(os.environ, {}, clear=True):
            cat = tablecheck.TableCheckCatalog(api_key="", use_public_web=False)
            self.assertFalse(cat.supports_direct_lookup)
            with self.assertRaises(tablecheck.UnsupportedLookupError):
                cat.search(SearchQuery(area="Ginza", keyword="sushi"))

            search_res = tablecheck.search(
                argparse.Namespace(area="Ginza", keyword="sushi", locale="tw", limit=5),
                catalog=cat,
            )
            self.assertEqual(search_res["status"], "unsupported")
            self.assertEqual(search_res["availability_status"], "unsupported")
            self.assertEqual(search_res["results"], [])

            detail_res = tablecheck.detail(
                argparse.Namespace(url="https://www.tablecheck.com/en/shops/fixture-ginza-sushi/reserve", locale="tw"),
                catalog=cat,
            )
            self.assertEqual(detail_res["status"], "unsupported")
            self.assertEqual(detail_res["id"], "fixture-ginza-sushi")
            self.assertEqual(detail_res["provider_id"], "tablecheck:fixture-ginza-sushi")
            self.assertEqual(
                detail_res["booking_url"],
                "https://www.tablecheck.com/zh-TW/shops/fixture-ginza-sushi/reserve",
            )

    def test_vacancy_reports_unsupported_and_preserves_official_booking_url(self):
        cat = tablecheck.TableCheckCatalog(api_key="", use_public_web=False)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        args = argparse.Namespace(
            name=None,
            url="https://www.tablecheck.com/en/shops/fixture-ginza-sushi/reserve",
            id=None,
            area=None,
            date=tomorrow,
            time="19:00",
            people=2,
            days=3,
            locale="tw",
        )
        res = availability.vacancy(args, catalog=cat)
        self.assertFalse(res["available"])
        self.assertEqual(res["availability_status"], "unsupported")
        self.assertEqual(res["availability_reason"], "credentials_missing")
        self.assertEqual(
            res["booking_url"],
            "https://www.tablecheck.com/zh-TW/shops/fixture-ginza-sushi/reserve",
        )
        self.assertNotIn("availability_7d", res)


class TableCheckAuthorizedApiTest(unittest.TestCase):
    def test_directory_search_and_detail_with_fixtures(self):
        directory_payload = _load_fixture("directory_search.json")
        detail_payload = _load_fixture("shop_detail.json")
        calls = []

        def fake_request(url, headers, timeout):
            calls.append((url, headers))
            if "/shops/fixture-ginza-sushi" in url:
                return detail_payload
            return directory_payload

        cat = tablecheck.TableCheckCatalog(api_key="tc_test_key", request_fn=fake_request)
        rows = cat.search(SearchQuery(area="Ginza", max_lunch_budget=9000, locale="en"))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["provider"], "tablecheck")
        self.assertEqual(rows[0]["provider_id"], "tablecheck:fixture-ginza-sushi")
        self.assertIsNone(rows[0]["rating"])
        self.assertIsNone(rows[0]["reviews"])
        self.assertTrue(rows[0]["preliminary"])
        self.assertTrue(rows[0]["checked_at"].endswith("Z"))
        self.assertEqual(calls[0][1]["Authorization"], "Bearer tc_test_key")

        detail = cat.detail("https://www.tablecheck.com/en/shops/fixture-ginza-sushi", "en")
        self.assertEqual(detail["name"], "Fixture Ginza Sushi")
        self.assertEqual(detail["address"], "1-2-3 Ginza, Chuo-ku, Tokyo")
        self.assertEqual(detail["geo"], {"lat": 35.6719, "lng": 139.7654})
        self.assertEqual(len(detail["courses"]), 1)

    def test_availability_exact_nearby_and_no_match(self):
        avail_payload = _load_fixture("availability_slots.json")
        cat = tablecheck.TableCheckCatalog(api_key="tc_test_key", request_fn=lambda *_: avail_payload)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()

        exact_args = argparse.Namespace(
            name="Fixture Ginza Sushi",
            url="https://www.tablecheck.com/en/shops/fixture-ginza-sushi/reserve",
            id=None,
            area="Ginza",
            date=tomorrow,
            time="19:00",
            people=2,
            days=1,
            locale="en",
        )
        exact = availability.vacancy(exact_args, catalog=cat)
        self.assertTrue(exact["available"])
        self.assertEqual(exact["availability_status"], "available")
        self.assertEqual(exact["matches"][0]["available_times"], ["17:30", "19:00"])

        nearby_args = argparse.Namespace(**{
            **vars(exact_args),
            "name": "Fixture Nearby Bistro",
            "url": "https://www.tablecheck.com/en/shops/fixture-nearby-only",
            "time": "19:00",
        })
        nearby = availability.vacancy(nearby_args, catalog=cat)
        self.assertFalse(nearby["available"])
        self.assertEqual(nearby["availability_status"], "unknown")
        self.assertEqual(nearby["availability_reason"], "nearby_slots_only")

        missing_args = argparse.Namespace(**{
            **vars(exact_args),
            "name": "Missing Shop",
            "url": "https://www.tablecheck.com/en/shops/not-in-results",
        })
        missing = availability.vacancy(missing_args, catalog=cat)
        self.assertFalse(missing["available"])
        self.assertEqual(missing["availability_status"], "unknown")
        self.assertEqual(missing["availability_reason"], "no_matching_result")

    def test_throttling_and_unauthorized_errors(self):
        def raise_429(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "45"}, io.BytesIO(b""))

        def fake_request_429(url, headers, timeout):
            return tablecheck._default_request(url, headers, timeout)

        from tempfile import TemporaryDirectory
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp.name}),
            patch("tabetai.providers.transport.paced.keepalive.warm_host"),
            patch("urllib.request.urlopen", side_effect=raise_429),
        ):
            cat = tablecheck.TableCheckCatalog(api_key="tc_test_key", request_fn=fake_request_429)
            with self.assertRaises(tablecheck.TableCheckAPIError) as ctx:
                cat.search(SearchQuery(area="Ginza"))
            self.assertEqual(ctx.exception.code, 429)
            self.assertEqual(ctx.exception.payload["reason"], "rate_limited")
            self.assertEqual(ctx.exception.payload["retry_after_s"], 45)


class _StubSession:
    """Minimal stand-in exposing the shop() method TableCheckCatalog uses."""

    def __init__(self, payload):
        self._payload = payload
        self.calls = []

    def shop(self, slug, *, locale=None):
        self.calls.append((slug, locale))
        return self._payload


class TableCheckSessionCatalogTest(unittest.TestCase):
    # Real GET /v2/shops/{slug} response shape (captured from the production web app).
    SHOP = {
        "shops": [{
            "slug": "bohiramatsu",
            "name_translations": [
                {"translation": "フィリップ・ミル 東京", "locale": "ja"},
                {"translation": "Philippe Mille Tokyo", "locale": "en"},
            ],
            "cuisines": ["french"],
            "budget_lunch_avg": "15000.0",
            "budget_dinner_avg": "30000.0",
            "currency": "JPY",
            "geocode": {"lat": 35.6668045, "lon": 139.7306596},
            "alt_address": {"region": "Tokyo", "city": "Minato-ku", "street": "9-7-4 Akasaka",
                            "street2": "Garden terrace 4F", "postal_code": "107-0052", "country": "JP"},
            "phone": "+81354133282",
            "images": [{"original": "https://cdn0.tablecheck.com/a.jpg", "large": "https://cdn0.tablecheck.com/a-lg.jpg"}],
            "tags": ["formal", "quiet"],
        }]
    }

    def test_detail_via_session_uses_v2_and_normalizes(self):
        session = _StubSession(self.SHOP)
        cat = tablecheck.TableCheckCatalog(session=session)
        self.assertTrue(cat.supports_direct_lookup)
        self.assertFalse(cat.supports_search)

        detail = cat.detail("https://www.tablecheck.com/en/shops/bohiramatsu", "en")
        self.assertEqual(session.calls, [("bohiramatsu", "en")])
        self.assertEqual(detail["name"], "Philippe Mille Tokyo")
        self.assertEqual(detail["cuisine"], "french")
        self.assertEqual(detail["geo"], {"lat": 35.6668045, "lng": 139.7306596})
        self.assertIn("Minato-ku", detail["address"])
        self.assertEqual(detail["telephone"], "+81354133282")
        self.assertEqual(detail["budget_lunch"], "JPY 15,000")
        self.assertEqual(detail["budget_dinner"], "JPY 30,000")
        self.assertEqual(detail["hero_photo_url"], "https://cdn0.tablecheck.com/a.jpg")
        # TableCheck exposes no rating here; it must never be synthesized.
        self.assertIsNone(detail["rating"])
        self.assertIsNone(detail["reviews"])

    def test_search_unsupported_in_session_only_mode(self):
        cat = tablecheck.TableCheckCatalog(session=_StubSession(self.SHOP))
        with self.assertRaises(tablecheck.UnsupportedLookupError):
            cat.search(SearchQuery(area="Ginza"))
        res = tablecheck.search(argparse.Namespace(area="Ginza", locale="en", limit=5), catalog=cat)
        self.assertEqual(res["status"], "unsupported")
        self.assertIn("detail", res["note"])


class TableCheckPublicWebTest(unittest.TestCase):
    RESERVE_HTML = """
    <html><head><title>Fixture Steak Tokyo - TableCheck</title></head><body>
    <select name="reservation[start_at_epoch]">
      <option value="">-- Select Time --</option>
      <option value="1798165800">11:30 AM</option>
      <option value="1798192800">7:00 PM</option>
    </select>
    <div class="menu-item-data" data-id="m1" data-name="Prefix Lunch" data-menu-type="main"></div>
    <div class="menu-item-price">¥ 4,300 (Tax incl.)</div>
    <div class="menu-item-description">Appetizer and main dish</div>
    </body></html>
    """

    SEARCH_V4 = {
        "root": {
            "children": [
                {
                    "fields": {
                        "slug": "fixture-steak-tokyo",
                        "name": "Fixture Steak Tokyo",
                        "names": {"en": "Fixture Steak Tokyo", "zh-TW": "東京牛排"},
                        "cuisines": ["steak"],
                        "budget_lunch_avg": 4300,
                        "budget_dinner_avg": 12000,
                        "location": {"lat": 35.67, "lng": 139.76},
                    }
                }
            ]
        }
    }

    @staticmethod
    def grid(payload, timeout=25.0):
        """Seats at 18:30 and 19:00 in Japan, whatever the page lists."""
        day = payload["start_at"][:10]
        return {"availability_grid": {"code": "success", "data": [{"t": f"{day}T{t}:00Z", "a": True} for t in ("09:30", "10:00")]}}

    def test_public_search_detail_menus_and_vacancy(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        cat = tablecheck.TableCheckCatalog(
            api_key="",
            use_public_web=True,
            request_fn=lambda url, headers, timeout: self.SEARCH_V4,
            web_fetch_fn=lambda url, timeout=25.0: self.RESERVE_HTML,
            grid_fn=self.grid,
        )
        self.assertTrue(cat.supports_search)
        self.assertTrue(cat.supports_direct_lookup)

        rows = cat.search(SearchQuery(area="Ginza", keyword="Steak", locale="tw"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "fixture-steak-tokyo")
        self.assertEqual(rows[0]["name"], "東京牛排")

        detail = cat.detail("https://www.tablecheck.com/en/shops/fixture-steak-tokyo", "en")
        self.assertEqual(detail["name"], "Fixture Steak Tokyo")
        self.assertEqual(len(detail["courses"]), 1)
        self.assertEqual(detail["courses"][0]["price_jpy"], 4300)
        self.assertEqual(detail["courses"][0]["summary"], "Appetizer and main dish")
        self.assertEqual(detail["courses"][0]["meal"], "lunch")
        self.assertNotIn("menus", detail)  # the courses again, under another name
        self.assertEqual(detail["available_times"], [])  # the page lists opening times, not seats

        vac = availability.vacancy(
            argparse.Namespace(
                name="東京牛排",
                url="https://www.tablecheck.com/en/shops/fixture-steak-tokyo/reserve",
                id=None,
                area="Ginza",
                date=tomorrow,
                time="19:00",
                people=2,
                days=1,
                locale="tw",
            ),
            catalog=cat,
        )
        self.assertTrue(vac["available"])
        self.assertEqual(vac["availability_status"], "available")
        self.assertEqual(vac["matches"][0]["available_times"], ["18:30", "19:00"])


class TableCheckCliTest(unittest.TestCase):
    def test_cli_routes_search_detail_and_vacancy_for_tablecheck(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with patch.dict(os.environ, {}, clear=True), patch.object(
            tablecheck, "_default_request", return_value=TableCheckPublicWebTest.SEARCH_V4
        ), patch.object(
            tablecheck, "_default_web_fetch", return_value=TableCheckPublicWebTest.RESERVE_HTML
        ), patch.object(tablecheck, "_default_availability_grid", TableCheckPublicWebTest.grid):
            buf = io.StringIO()
            with patch.object(sys, "argv", ["tabetai", "search", "--provider", "tablecheck", "--area", "Ginza"]), patch("sys.stdout", buf):
                cli.main()
            s_out = json.loads(buf.getvalue())
            self.assertEqual(s_out["status"], "ok")
            self.assertEqual(s_out["results"][0]["id"], "fixture-steak-tokyo")

            buf = io.StringIO()
            with patch.object(sys, "argv", ["tabetai", "detail", "--url", "https://www.tablecheck.com/en/shops/fixture-steak-tokyo/reserve"]), patch("sys.stdout", buf):
                cli.main()
            d_out = json.loads(buf.getvalue())
            self.assertEqual(d_out["name"], "Fixture Steak Tokyo")
            self.assertEqual(len(d_out["courses"]), 1)

            buf = io.StringIO()
            with patch.object(sys, "argv", ["tabetai", "vacancy", "--url", "https://www.tablecheck.com/en/shops/fixture-steak-tokyo/reserve", "--date", tomorrow, "--time", "19:00"]), patch("sys.stdout", buf):
                cli.main()
            v_out = json.loads(buf.getvalue())
            self.assertTrue(v_out["available"])

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "booking-check", "--url", "https://www.tablecheck.com/en/shops/fixture-steak-tokyo/reserve", "--date", tomorrow, "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            bc_out = json.loads(buf.getvalue())
            self.assertEqual(bc_out["provider"], "tablecheck")
            self.assertTrue(bc_out["slot_available"])
            self.assertTrue(bc_out["form"]["guest_booking_supported"])
