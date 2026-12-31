import argparse
from datetime import date, timedelta
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli
from tabetai.application.search import availability
from tabetai.application.integration.combined import OtherSources
from tabetai.localization.access import render_access
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import ikyu

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ikyu"

SEARCH_HTML = """
<div>
  <a href="/116808">Fixture Kaiseki Ginza</a>
  <a href="/116808/reviews">4.35 （ 128 件）</a>
</div>
"""

PLANS_GQL = {
    "data": {
        "restaurant": {
            "restaurantId": "116808",
            "name": "Fixture Kaiseki Ginza",
            "searchPlans": {
                "seatOnlyPlans": [
                    {
                        "plan": {
                            "planId": "11461212",
                            "description": "席のみ予約",
                            "mealPeriod": "DINNER",
                            "price": 0,
                        }
                    }
                ],
                "courses": [
                    {
                        "course": {
                            "courseId": "20403074",
                            "name": "季節の懐石コース",
                            "menuText": "前菜・お造り・焼物・食事・甘味",
                        },
                        "plans": [
                            {
                                "plan": {
                                    "planId": "12314057",
                                    "description": "乾杯ドリンク付",
                                    "mealPeriod": "DINNER",
                                    "price": 15000,
                                }
                            }
                        ],
                    }
                ],
            },
        }
    }
}

TIMES_GQL = {"data": {"restaurant": {"reservableTimes": ["18:00", "19:00", "20:00"]}}}


class IkyuUrlTest(unittest.TestCase):
    def test_extracts_id_and_builds_official_handoff_url(self):
        url = "https://restaurant.ikyu.com/116808/?num_guests=2&visit_date=2026-12-25"
        self.assertTrue(ikyu.is_ikyu_url(url))
        self.assertEqual(ikyu.ikyu_id(url), "116808")
        self.assertEqual(ikyu.canonical_url(url), "https://restaurant.ikyu.com/116808/")
        self.assertEqual(
            ikyu.booking_url(url, "tw", date="2026-12-25", time="19:00", people=2),
            "https://restaurant.ikyu.com/116808/?visit_date=2026-12-25&visit_time=19%3A00&num_guests=2",
        )

    def test_rejects_non_ikyu_or_insecure_urls(self):
        self.assertFalse(ikyu.is_ikyu_url("http://restaurant.ikyu.com/116808/"))
        self.assertFalse(ikyu.is_ikyu_url("https://evil.example/116808/"))
        self.assertFalse(ikyu.is_ikyu_url("https://user:pass@restaurant.ikyu.com/116808/"))
        self.assertIsNone(ikyu.ikyu_id("https://www.tablecheck.com/en/shops/demo"))


class IkyuFullCatalogTest(unittest.TestCase):
    def test_detail_parses_json_ld_and_courses_and_plans(self):
        html = (FIXTURES / "restaurant_detail.html").read_text(encoding="utf-8")

        def fake_gql(query, variables, restaurant_id=None):
            if "ReservableItemsSearchPlans" in query:
                return PLANS_GQL
            if "GetTimes" in query:
                return TIMES_GQL
            return {}

        cat = ikyu.IkyuCatalog(fetch_fn=lambda url, locale: html, graphql_fn=fake_gql)
        info = cat.detail("https://restaurant.ikyu.com/116808/?num_guests=2", "tw")
        self.assertEqual(info["provider"], "ikyu")
        self.assertEqual(info["id"], "116808")
        self.assertEqual(info["provider_id"], "ikyu:116808")
        self.assertEqual(info["name"], "Fixture Kaiseki Ginza")
        self.assertEqual(info["cuisine"], "Kaiseki / Japanese")
        self.assertEqual(info["address"], "東京都中央区銀座1-2-3")
        self.assertEqual(info["geo"], {"lat": 35.6731, "lng": 139.7671})
        self.assertIsNone(info["rating"])
        self.assertIsNone(info["reviews"])
        self.assertEqual(len(info["hero_photo_urls"]), 3)
        self.assertEqual(info["booking_url"], "https://restaurant.ikyu.com/116808/")
        self.assertEqual(len(info["courses"]), 1)
        self.assertEqual(info["courses"][0]["name"], "季節の懐石コース")
        self.assertEqual(info["courses"][0]["price_num"], 15000)
        self.assertEqual(len(info["seat_only_plans"]), 1)

    def test_access_names_the_line_and_station_as_the_site_does(self):
        def read(lang, *items):
            text = ikyu._format_accesses([dict(zip(("line", "station", "note"), item)) for item in items])
            return render_access(text, lang)

        gate, metro = ("JR", "名古屋", "広小路口 徒歩4分"), ("地下鉄東山", "伏見", "徒歩11分")
        self.assertEqual(read("ja", gate, metro), "JR名古屋駅（広小路口）から徒歩4分；地下鉄東山線伏見駅から徒歩11分")
        self.assertEqual(read("zh-TW", gate), "JR名古屋站（広小路口）步行4分鐘")
        self.assertEqual(read("en", ("東京メトロ銀座", "京橋(東京都)", "出口７から徒歩5分")),
                         "京橋 Station (東京メトロ銀座線), 5 min walk")
        # A station without a walking time keeps its own words, and never joins the next one.
        self.assertEqual(read("en", ("JR", "名古屋", "駅直結"), metro),
                         "JR 名古屋駅 駅直結; 伏見 Station (地下鉄東山線), 11 min walk")
        # Driving directions matter only when no station is given.
        car = ("お車の場合 梅田から約15分", None, None)
        self.assertEqual(read("en", metro, car), "伏見 Station (地下鉄東山線), 11 min walk")
        self.assertEqual(read("ja", car), "お車の場合 梅田から約15分")

    def test_a_hotels_own_links_are_not_part_of_the_name_or_address(self):
        def read(name, address):
            page = "".join(f"<section><h3>{k}</h3><div>{v}</div></section>" for k, v in (("名前", name), ("住所", address)))
            info = ikyu.parse_detail(page, "https://restaurant.ikyu.com/156969/")
            return info["name"], info["address"]

        self.assertEqual(
            read("見本／都ホテル 京都 <a>都ホテル 京都内レストランはこちら</a>",
                 "京都府 京都市南区見本町17 都ホテル 京都1F <a>都ホテル 京都の宿泊予約はこちら</a>"),
            ("見本／都ホテル 京都", "京都府 京都市南区見本町17 都ホテル 京都1F"))
        # The link can be the only place that names the building.
        self.assertEqual(read("見本", "京都府 京都市下京区見本町466 <a>見本ホテルの宿泊予約はこちら</a>"),
                         ("見本", "京都府 京都市下京区見本町466 見本ホテル"))
        self.assertEqual(read("見本", "京都府 京都市東山区見本町7 見本ツリー 京都の宿泊予約はこちら")[1],
                         "京都府 京都市東山区見本町7 見本ツリー 京都")

    def test_detail_extracts_photos_without_json_ld(self):
        html = (
            '<html><head><title>焼肉かなう 新宿店 - 一休.comレストラン</title>'
            '<meta property="og:image" content="https://restaurant.img-ikyu.com/rsDatas/rsData157000/r156969/orig/156969ga10000006.jpg">'
            '</head><body>'
            '<img src="https://restaurant.img-ikyu.com/rsDatas/rsData157000/r156969/orig/156969ga10000006.jpg?auto=compress">'
            '<img src="https://restaurant.img-ikyu.com/rsDatas/rsData157000/r156969/orig/156969ga10000007.jpg?auto=compress">'
            '<img src="https://restaurant.img-ikyu.com/rsDatas/rsData100500/r100416/orig/100416ga10000805.jpg">'
            '<div>4.16 - 良い (622件)</div>'
            '</body></html>'
        )
        info = ikyu.parse_detail(html, "https://restaurant.ikyu.com/156969/")
        self.assertEqual(info["name"], "焼肉かなう 新宿店")
        self.assertEqual((info["rating"], info["reviews"]), (4.16, 622))
        self.assertEqual(
            info["hero_photo_urls"],
            [
                "https://restaurant.img-ikyu.com/rsDatas/rsData157000/r156969/orig/156969ga10000006.jpg",
                "https://restaurant.img-ikyu.com/rsDatas/rsData157000/r156969/orig/156969ga10000007.jpg",
            ],
        )

    def test_search_and_vacancy_with_graphql_slots(self):
        detail_html = (FIXTURES / "restaurant_detail.html").read_text(encoding="utf-8")

        def fake_fetch(url, locale):
            return SEARCH_HTML if "/search" in url else detail_html

        def fake_gql(query, variables, restaurant_id=None):
            if "GetTimes" in query:
                return TIMES_GQL
            return PLANS_GQL

        cat = ikyu.IkyuCatalog(fetch_fn=fake_fetch, graphql_fn=fake_gql)
        self.assertTrue(cat.supports_direct_lookup)
        rows = cat.search(SearchQuery(area="Ginza", keyword="kaiseki"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Fixture Kaiseki Ginza")
        self.assertEqual(rows[0]["rating"], 4.35)
        self.assertEqual(rows[0]["reviews"], 128)

        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        res = availability.vacancy(
            argparse.Namespace(
                name=None,
                url="https://restaurant.ikyu.com/116808/",
                id=None,
                area=None,
                date=tomorrow,
                time="19:00",
                people=2,
                days=1,
                locale="tw",
            ),
            catalog=cat,
        )
        self.assertTrue(res["available"])
        self.assertEqual(res["availability_status"], "available")
        self.assertEqual(res["matches"][0]["available_times"], ["18:00", "19:00", "20:00"])

    def test_search_uses_suggestions_json_when_available(self):
        cat = ikyu.IkyuCatalog(
            suggestions_fn=lambda q: {
                "restaurants": [{"name": "焼肉うしごろ新宿三丁目店", "restaurantId": "117069"}]
            }
        )
        rows = cat.search(SearchQuery(area="新宿", keyword="焼肉", limit=5))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "117069")
        self.assertEqual(rows[0]["name"], "焼肉うしごろ新宿三丁目店")

    def test_listing_and_identity_for_combined_search(self):
        detail_html = (FIXTURES / "restaurant_detail.html").read_text(encoding="utf-8")
        cat = ikyu.IkyuCatalog(
            fetch_fn=lambda url, locale: detail_html,
            suggestions_fn=lambda q: {
                "restaurants": [{"name": "Fixture Kaiseki Ginza", "restaurantId": "116808"}]
            },
        )
        rows = cat.listing(SearchQuery(area="Ginza", genre="kaiseki", limit=5))
        self.assertEqual(len(rows), 1)
        # Suggestions name no district or cuisine. The search words are not evidence of either.
        self.assertIsNone(rows[0]["area_genre"])
        others = OtherSources({"ikyu": cat}, SearchQuery(area="Ginza", genre="kaiseki", limit=5))
        others.arrived(2)
        self.assertEqual(others.new_places([]), [])
        same = {"name": "Fixture Kaiseki Ginza"}
        self.assertEqual([x["provider"] for x in others.also_on(same, cat.identity(rows[0], "tw"), "tw")], ["ikyu"])
        ident = cat.identity(rows[0], "tw")
        self.assertEqual(ident["geo"], {"lat": 35.6731, "lng": 139.7671})


class IkyuCliTest(unittest.TestCase):
    def test_cli_routes_search_detail_and_vacancy_for_ikyu(self):
        detail_html = (FIXTURES / "restaurant_detail.html").read_text(encoding="utf-8")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()

        def fake_fetch(url, locale="tw"):
            return SEARCH_HTML if "/search" in url else detail_html

        def fake_gql(query, variables, restaurant_id=None):
            return TIMES_GQL if "GetTimes" in query else PLANS_GQL

        with patch.object(ikyu, "fetch", side_effect=fake_fetch), patch.object(
            ikyu, "fetch_route_data", return_value=""
        ), patch.object(
            ikyu, "fetch_graphql", side_effect=fake_gql
        ), patch.object(ikyu, "fetch_suggestions", return_value={}):
            buf = io.StringIO()
            with patch.object(sys, "argv", ["tabetai", "search", "--provider", "ikyu", "--area", "Ginza"]), patch(
                "sys.stdout", buf
            ):
                cli.main()
            search_out = json.loads(buf.getvalue())
            self.assertEqual(search_out["status"], "ok")
            self.assertEqual(search_out["results"][0]["name"], "Fixture Kaiseki Ginza")

            buf = io.StringIO()
            with patch.object(
                sys, "argv", ["tabetai", "detail", "--url", "https://restaurant.ikyu.com/116808/"]
            ), patch("sys.stdout", buf):
                cli.main()
            detail_out = json.loads(buf.getvalue())
            self.assertEqual(detail_out["provider"], "ikyu")
            self.assertEqual(detail_out["name"], "Fixture Kaiseki Ginza")
            self.assertEqual(len(detail_out["courses"]), 1)

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "vacancy", "--url", "https://restaurant.ikyu.com/116808/", "--date", tomorrow, "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            vacancy_out = json.loads(buf.getvalue())
            self.assertTrue(vacancy_out["available"])
            self.assertEqual(vacancy_out["availability_status"], "available")

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "booking-check", "--url", "https://restaurant.ikyu.com/116808/", "--date", tomorrow, "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            bc_out = json.loads(buf.getvalue())
            self.assertEqual(bc_out["provider"], "ikyu")
            self.assertTrue(bc_out["slot_available"])
            self.assertEqual(len(bc_out["form"]["plans"]), 2)

    def test_restaurants_v2_search_with_filters_and_paging(self):
        captured = {}

        def fake_restaurants(inp, *, start=0, end=20):
            captured["inp"] = inp
            captured["range"] = (start, end)
            return {
                "searchRestaurants": {
                    "totalCount": 1,
                    "edges": [{
                        "node": {
                            "restaurantId": "123456",
                            "name": "個室焼肉 銀座",
                            "area": {"displayName": "銀座"},
                            "genre": {"displayName": "焼肉"},
                            "rating": {"totalCount": 42, "totalValue": 4.25},
                            "lunchReferencePriceRange": {"lower": 3000, "upper": 3999},
                            "dinnerReferencePriceRange": {"lower": 8000, "upper": 9999},
                            "phoneNumber": "03-1234-5678",
                            "images": [{"url": "https://restaurant.img-ikyu.com/rsDatas/r123456/orig/1.jpg"}],
                            "description": "完全個室の焼肉店",
                        }
                    }],
                }
            }

        cat = ikyu.IkyuCatalog(restaurants_fn=fake_restaurants, graphql_fn=lambda *a, **k: {})
        rows = cat.search(SearchQuery(
            area="Ginza",
            genre="yakiniku",
            private_room=True,
            non_smoking=True,
            kid_friendly=True,
            ayce_drink=True,
            budget_min=3000,
            budget_max=10000,
            sort="rating",
            start_page=2,
        ))
        self.assertEqual(captured["range"], (20, 40))
        self.assertEqual(captured["inp"]["seatTypes"], ["PRIVATE_ROOM", "SEMI_PRIVATE_ROOM"])
        self.assertFalse(captured["inp"]["smokingAllowed"])
        self.assertEqual(captured["inp"]["childUses"], ["PRE_SCHOOLERS"])
        self.assertTrue(captured["inp"]["freeFlow"])
        self.assertEqual(captured["inp"]["sortOrder"], "REVIEW")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["rating"], rows[0]["reviews"]), (4.25, 42))
        self.assertEqual(rows[0]["telephone"], "03-1234-5678")
        self.assertEqual(rows[0]["budget_lunch_low"], 3000)

        for genre, expected_id in (("crab", "38"), ("gyutan", "65")):
            inp = ikyu._build_restaurants_input(SearchQuery(area="Ginza", genre=genre))
            self.assertEqual(inp["genreFeatureIds"], [expected_id], genre)

    def test_route_data_replaces_html_and_stops_on_refusal(self):
        from tabetai.providers.transport.errors import status_error

        turbo = json.dumps([
            {"_1": 2},
            "routes/$restaurantId",
            {"_3": 4},
            "data",
            {"_5": 6},
            "restaurant",
            {
                "_7": 8, "_9": 10, "_11": 12, "_13": 14, "_15": 16,
                "_17": 18, "_19": 20, "_21": 22, "_23": 24, "_25": 26,
            },
            "name", "Fixture Bistro",
            "fullAddress", "Tokyo Chuo-ku 1-2-3",
            "phoneNumber", "03-0000-1111",
            "latitude", "35.671",
            "longitude", "139.764",
            "genre", {"_27": 28},
            "rating", {"_29": 30, "_31": 32},
            "openingHoursText", "11:30-14:00",
            "regularHolidayText", "Mon",
            "images", [33],
            "displayName", "French",
            "totalValue", 4.35,
            "totalCount", 12,
            {"_34": 35},
            "url", "https://restaurant.img-ikyu.com/rsDatas/r123456/orig/1.jpg",
        ])
        parsed = ikyu.parse_route_data(turbo, "https://restaurant.ikyu.com/123456/")
        self.assertEqual(parsed["name"], "Fixture Bistro")
        self.assertEqual(parsed["address"], "Tokyo Chuo-ku 1-2-3")
        self.assertEqual(parsed["geo"], {"lat": 35.671, "lng": 139.764})
        self.assertEqual((parsed["rating"], parsed["reviews"]), (4.35, 12))
        self.assertEqual(parsed["cuisine"], "French")
        self.assertEqual(len(parsed["hero_photo_urls"]), 1)

        # Prefers route data without fetching HTML.
        html_called = []
        cat = ikyu.IkyuCatalog(
            fetch_fn=lambda *a, **k: html_called.append(True) or "",
            route_data_fn=lambda vid: turbo,
            graphql_fn=lambda *a, **k: {},
        )
        info = cat.detail("https://restaurant.ikyu.com/123456/")
        self.assertEqual(info["name"], "Fixture Bistro")
        self.assertEqual(html_called, [])

        # Non-refusal error falls back to HTML.
        html_called.clear()
        cat_fb = ikyu.IkyuCatalog(
            fetch_fn=lambda *a, **k: (html_called.append(True) or "<html><title>Fallback Shop</title></html>"),
            route_data_fn=lambda vid: (_ for _ in ()).throw(OSError("down")),
            graphql_fn=lambda *a, **k: {},
        )
        self.assertEqual(cat_fb.detail("https://restaurant.ikyu.com/123456/")["name"], "Fallback Shop")
        self.assertEqual(html_called, [True])

        # Refusal (403) stops immediately without trying HTML.
        html_called.clear()
        cat_ref = ikyu.IkyuCatalog(
            fetch_fn=lambda *a, **k: html_called.append(True) or "",
            route_data_fn=lambda vid: (_ for _ in ()).throw(status_error("https://restaurant.ikyu.com/123456/", 403, "refused")),
            graphql_fn=lambda *a, **k: {},
        )
        with self.assertRaises(Exception):
            cat_ref.detail("https://restaurant.ikyu.com/123456/")
        self.assertEqual(html_called, [])

    def test_route_data_extracts_structured_reviews(self):
        turbo = json.dumps([
            {"_1": 2, "_3": 4},
            "routes/$restaurantId",
            {"_5": 6},
            "routes/$restaurantId.reviews",
            {"_5": 7},
            "data",
            {"_8": 9},
            {"_10": 11},
            "restaurant",
            {"_12": 13},
            "dehydratedState",
            {"_14": 15},
            "name", "Fixture Review Bistro",
            "queries", [16],
            {"_17": 18, "_19": 20},
            "queryKey", [21, 22],
            "state", {"_5": 23},
            "reviews", {"_24": 25},
            {"_8": 26},
            "restaurantId", "123456",
            {"_27": 28},
            "reviews2", {"_29": 30},
            "edges", [31],
            {"_32": 33},
            "node", {
                "_34": 35, "_36": 37, "_38": 39, "_40": 41, "_42": 43,
            },
            "userComment", "Great lunch service.",
            "userPostDate", "2026-11-27",
            "planName", "Lunch Set",
            "mealPeriod", "LUNCH",
            "rating", {"_44": 45},
            "totalValue", 4,
        ])
        parsed = ikyu.parse_route_data(turbo, "https://restaurant.ikyu.com/123456/")
        self.assertEqual(parsed["name"], "Fixture Review Bistro")
        self.assertEqual(len(parsed["reviews_recent"]), 1)
        self.assertEqual(parsed["reviews_recent"][0], {
            "rating": 4.0,
            "excerpt": "Great lunch service.",
            "visit": "2026-11-27",
            "title": "Lunch Set",
            "meal": "lunch",
        })

    def test_route_data_extracts_alacarte_menu(self):
        turbo = json.dumps([
            {"_1": 2},
            "routes/$restaurantId",
            {"_3": 4},
            "data",
            {"_5": 6},
            "restaurant",
            {"_7": 8, "_9": 10},
            "name", "Fixture Menu Bistro",
            "menus", {"_11": 12},
            "aLaCarte", {"_13": 14},
            "sections", [15],
            {"_16": 17, "_18": 19},
            "title", "Main",
            "items", [20, 21],
            {"_7": 22, "_23": 24, "_25": 26},
            {"_7": 22, "_23": 24, "_25": 26},
            "Wagyu Steak",
            "price", 4900,
            "description", "200g",
        ])
        parsed = ikyu.parse_route_data(turbo, "https://restaurant.ikyu.com/123456/")
        self.assertEqual(parsed["menu"], [
            {"name": "Wagyu Steak", "price_jpy": 4900, "currency": "JPY", "price_text": "4,900円", "desc": "200g", "category": "Main", "section": "Main", "source_url": "https://restaurant.ikyu.com/123456/"}
        ])
