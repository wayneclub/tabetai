"""Several providers, one list: each restaurant once, and Tabelog's speed kept."""
from pathlib import Path
import json
import os
import sys
from tempfile import TemporaryDirectory
from threading import Event, Timer
import time
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import test_pick_options as whole

from tabetai.providers.transport.errors import status_error
from tabetai.application.integration import combined
from tabetai.application.integration.combined import OtherSources, Routed
from tabetai.application.recommendation import enrichment
from tabetai.domain.venue import same_place
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import tabelog

os.environ["TABETAI_GOOGLE"] = "0"  # no test may reach Google

HERE = {"lat": 35.7000, "lng": 139.7700}
NEAR = {"lat": 35.7002, "lng": 139.7701}       # about 25 m
BLOCK = {"lat": 35.7018, "lng": 139.7700}      # about 200 m
FAR = {"lat": 35.7100, "lng": 139.7700}        # about 1.1 km


def place(name, geo=None, phone=None):
    return {"name": name, "geo": geo, "telephone": phone}


class SamePlaceTest(TestCase):
    def check(self, expected, a, b):
        self.assertIs(same_place(a, b), expected)
        self.assertIs(same_place(b, a), expected)

    def test_equal_name_at_the_same_spot_is_one_place(self):
        self.check(True, place("焼肉 山田", HERE), place("焼肉山田", NEAR))
        self.check(True, place("焼肉山田 上野店", HERE), place("焼肉山田", NEAR))

    def test_slogans_and_readings_do_not_hide_a_match(self):
        self.check(True, place("【個室完備】山田屋 上野店", HERE), place("山田屋 (やまだや) 上野店", NEAR))
        self.check(True, place("焼肉山田上野店", HERE), place("焼肉山田 上野店", NEAR))

    def test_same_phone_nearby_and_a_similar_name_is_one_place(self):
        self.check(True, place("和牛焼肉 山田屋", HERE, "03-1234-5678"), place("山田屋", BLOCK, "0312345678"))

    def test_the_same_named_branch_may_be_placed_a_block_away(self):
        self.check(True, place("一蘭 アトレ上野山下口店", HERE), place("一蘭 （いちらん） アトレ上野山下口店", BLOCK))

    def test_branches_and_neighbours_stay_apart(self):
        self.check(False, place("山田屋 上野店", HERE), place("山田屋 御徒町店", NEAR))
        self.check(False, place("山田屋 本店", HERE, "03-1234-5678"), place("山田屋 2号店", NEAR, "03-1234-5678"))
        self.check(False, place("鮨 青木", HERE, "03-1234-5678"), place("天ぷら 山川", NEAR, "03-1234-5678"))
        self.check(False, place("山田屋", HERE), place("山田屋", FAR))

    def test_a_hotel_or_kind_around_the_name_does_not_hide_a_match(self):
        self.check(True, place("鉄板焼 五山／ホテル京都", HERE), place("鉄板焼 五山", NEAR))
        self.check(True, place("花暦／ホテル大阪", HERE), place("日本料理「花暦」 / ホテル大阪", NEAR))
        self.check(True, place("ブッフェ「ル・プレ」／都ホテル", HERE), place("ル・プレ", NEAR))
        self.check(None, place("鉄板焼 五山／ホテル京都", HERE), place("鉄板焼 五山", BLOCK))

    def test_two_restaurants_in_one_hotel_stay_apart(self):
        phone = "03-1234-5678"
        for a, b in (("雲海／ホテル東京", "花梨／ホテル東京"), ("和食「雲海」／ホテル東京", "和食「花梨」／ホテル東京")):
            self.assertIsNot(same_place(place(a, HERE, phone), place(b, HERE, phone)), True)
        # Part of a name plus the hotel's own switchboard is not proof.
        self.assertIsNot(same_place(place("雲海／ホテル東京", HERE, phone),
                                    place("雲海 別館 / ホテル東京", HERE, phone)), True)

    def test_without_proof_it_is_only_possible(self):
        self.check(None, place("山田屋", HERE), place("山田屋"))
        self.check(None, place("山田屋", HERE), place("Yamadaya", NEAR))
        self.check(None, place("山田屋", HERE), place("山田屋", BLOCK))


class Fake:
    def __init__(self, rows=(), error=None, gate=None, details=None):
        self.rows, self.error, self.gate, self.details, self.asked, self.read = rows, error, gate, details or {}, 0, []

    def listing(self, query):
        self.asked += 1
        if self.gate:
            self.gate.wait(5)
        if self.error:
            raise self.error
        return [dict(r) for r in self.rows]

    def identity(self, row, locale):
        self.read.append(row["url"])
        return self.details[row["url"]]

    def enrich_shortlist(self, row, locale, **_):
        return {"name": row["name"], "from": "other"}


def row(provider, name, geo=None):
    return {"provider": provider, "id": name, "name": name, "url": f"https://{provider}.example/{name}",
            "geo": geo, "area_genre": "上野 / 焼肉", "rating": None, "reviews": None}


QUERY = SearchQuery(area="上野", genre="yakiniku")


def sources(states=None, **catalogs):
    return OtherSources(catalogs, QUERY, states=states)


class OtherSourcesTest(TestCase):
    def test_map_publication_rechecks_late_partner_list_without_reading(self):
        shop = row("google_maps", "Main Pizza", HERE)
        page = dict(row("a", "Main Pizza", NEAR), courses=[1], proven=True)
        catalog = Fake([page])
        other = sources(a=catalog)
        other.arrived(2)
        found, = other.map_matches(shop, {}, [])
        self.assertEqual(found["url"], page["url"])
        self.assertNotIn("courses", found)
        self.assertNotIn("proven", found)
        self.assertEqual(catalog.read, [])
        self.assertEqual(catalog.asked, 1)
        self.assertEqual(other.map_matches(shop, {}, [found]), [found])
        self.assertEqual(other.map_matches(shop, {"link_status": "unknown"}, []), [])
        other._publish("a", [page, dict(page, url="https://a.example/second")], "ok")
        self.assertEqual(other.map_matches(shop, {}, []), [])
        for wrong in (dict(page, geo=FAR), dict(page, market="US"), dict(page, provider="b")):
            other._publish("a", [wrong], "ok")
            self.assertEqual(other.map_matches(shop, {}, []), [])
        other._publish("a", [page], "paused")
        self.assertEqual(other.map_matches(shop, {}, []), [])

    def test_map_recheck_rejects_conflicting_ids_and_preserves_same_page_menu(self):
        shop = row("google_maps", "Main Pizza", HERE)
        page = row("a", "Main Pizza", NEAR)
        other = sources(a=Fake([dict(page, menu=[{"name": "Margherita"}])]))
        other.arrived(2)
        other._named[shop["url"]] = {"a": page}
        found, = other.map_matches(shop, {}, [])
        self.assertEqual(found["menu"], [{"name": "Margherita"}])
        other._named[shop["url"]] = {"a": dict(page, id="different")}
        self.assertEqual(other.map_matches(shop, {}, []), [])
        self.assertEqual(other.map_matches(dict(shop, provider="b"), {}, []), [])

    def test_a_slow_provider_is_not_waited_for(self):
        gate = Event()
        others = sources(slow=Fake([row("slow", "山田屋")], gate=gate), quick=Fake([row("quick", "川島")]))
        others.arrived(1)
        started = time.monotonic()
        self.assertEqual([r["name"] for r in others.new_places([])], ["川島"])
        self.assertLess(time.monotonic() - started, 0.2)
        self.assertEqual(others.report()["slow"], "late")
        gate.set()

    def test_a_lost_main_list_waits_for_a_late_one(self):
        gate = Event()
        others = sources(late=Fake([row("late", "山田屋")], gate=gate))
        Timer(0.3, gate.set).start()
        with patch.object(combined, "ALONE_S", 0.1), patch.object(combined, "LAST_S", 3):
            self.assertTrue(others.fallback("main", status_error("", 403, "no", None)))
        self.assertEqual(others.report()["main"], "limited")

    def test_one_request_each_and_every_state_is_named(self):
        no_area = ValueError("no area")
        no_area.payload = {"reason": "no_area"}
        fakes = {"a": Fake([row("a", "山田屋")]), "b": Fake(error=no_area),
                 "c": Fake(error=status_error("", 403, "no", None)), "d": Fake(error=OSError("down"))}
        others = sources({"ikyu": "not_connected"}, **fakes)
        others.arrived(2)
        self.assertEqual(others.report(), {"a": "ok", "b": "no_area", "c": "refused", "d": "failed",
                                           "ikyu": "not_connected"})
        self.assertEqual([f.asked for f in fakes.values()], [1, 1, 1, 1])

    def test_only_proven_duplicates_and_skipped_urls_are_removed(self):
        others = sources(a=Fake([row("a", "山田屋"), row("a", "川島", HERE), row("a", "木村")]),
                         b=Fake([row("b", "川島", NEAR), row("b", "山田屋 御徒町店")]))
        others.arrived(2)
        new = others.new_places([place("山田屋 上野店")], skip=["https://a.example/木村"])
        self.assertEqual([(r["provider"], r["name"]) for r in new],
                         [("a", "山田屋"), ("a", "川島"), ("b", "山田屋 御徒町店")])

    def test_a_shown_card_is_not_offered_again_from_another_platform(self):
        from tabetai.application.recommendation.publication import _known_places
        others = sources(b=Fake([row("b", "焼き鳥 見本", NEAR), row("b", "川島", HERE)]))
        others.arrived(1)
        card = {"name": "燒鳥 Mihon", "url": "https://a.example/mihon", "provider": "a"}
        self.assertEqual(len(others.preview([card])["elsewhere"]), 2)
        known = _known_places([(card, {"venue_alias": "焼き鳥 見本", "geo": HERE}, None)])
        self.assertEqual([r["name"] for r in others.preview(known)["elsewhere"]], ["川島"])

    def test_all_sources_reach_ranking_without_a_per_source_turn(self):
        busy = [row("a", f"店{i}") for i in range(12)]
        other = row("b", "炭火焼 山田屋")
        catalogs = sources(a=Fake(busy), b=Fake([other]))
        catalogs.arrived(2)
        new = catalogs.new_places([place("山田屋"), busy[0]])
        self.assertEqual(len(new), 12)
        self.assertIn(other["url"], [r["url"] for r in new])
        self.assertNotIn(busy[0]["url"], [r["url"] for r in new])
        preview = catalogs.preview([place("山田屋"), busy[0]])
        self.assertEqual(len(preview["elsewhere"]), 3)
        self.assertEqual(preview["elsewhere"][0]["url"], busy[1]["url"])
        self.assertEqual(catalogs.also_on(place("山田屋"), {}, "tw"), [])

    def test_cross_script_brand_and_branch_spelling(self):
        latin = place("Le Supreme ジェイアール名古屋高島屋店", HERE)
        kana = place("ル･シュプレーム｜髙島屋JR名古屋店", NEAR)
        self.assertTrue(same_place(latin, kana))
        self.assertIsNone(same_place(latin, {**kana, "geo": None}))
        self.assertFalse(same_place(latin, place("ル・シュプレーム 栄生店", NEAR)))
        self.assertTrue(same_place(place("カフェ 新宿伊勢丹店", HERE), place("カフェ 伊勢丹新宿店", NEAR)))

    def test_same_name_at_nearly_identical_pins_with_conflicting_door_numbers(self):
        a = dict(place("き田たけうどん", HERE), address="浪速区難波中2-4-17")
        b = dict(row("b", a["name"], HERE), address="浪速区難波中２丁目４−４")
        self.assertTrue(same_place(a, b))
        catalogs = sources(b=Fake([b]))
        catalogs.arrived(2)
        self.assertEqual(catalogs.new_places([a]), [])

    def test_a_place_without_a_cuisine_label_is_not_offered(self):
        others = sources(a=Fake([{**row("a", "山田屋"), "area_genre": None}]))
        others.arrived(2)
        self.assertEqual(others.new_places([]), [])

    def test_list_proof_precedes_identity_reads_and_source_owns_the_url(self):
        uncertain, proven = row("a", "山田屋"), row("a", "山田屋", NEAR)
        proven["url"] += "/confirmed"
        del proven["provider"]
        catalog = Fake([uncertain, proven])
        others = sources(a=catalog)
        self.assertTrue(others.arrived(2))
        self.assertEqual(others.also_on(place("山田屋"), {"geo": HERE}, "tw"),
                         [{"provider": "a", "url": proven["url"]}])
        self.assertEqual(catalog.read, [])

    def test_another_booking_page_needs_proof(self):
        listed, unproven, other = row("a", "山田屋", NEAR), row("b", "山田屋"), row("b", "山田屋 御徒町店")
        b = Fake([unproven, other], details={unproven["url"]: place("山田屋", NEAR, "03-1234-5678")})
        others = sources(a=Fake([listed]), b=b)
        others.arrived(2)
        links = others.also_on(place("山田屋 上野店"), {"geo": HERE, "telephone": "03-1234-5678"}, "tw")
        self.assertEqual([x["provider"] for x in links], ["a", "b"])
        self.assertEqual(b.read, [unproven["url"]])  # one read, and none for a different branch

    def test_a_page_that_disagrees_or_fails_is_left_out(self):
        far = row("b", "山田屋")
        others = sources(b=Fake([far], details={far["url"]: place("山田屋", FAR)}), c=Fake([row("c", "山田屋")]))
        others.arrived(2)
        self.assertEqual(others.also_on(place("山田屋"), {"geo": HERE}, "tw"), [])

    def test_details_go_to_the_provider_that_listed_the_place(self):
        class Main:
            def enrich_shortlist(self, row, locale, **_):
                return {"from": "main"}

            def menus(self, row, locale, info):
                return {"menus": ["main"]}

            def search(self, query):
                return ["main"]

        catalog = Routed(Main(), {"a": Fake()})
        self.assertEqual(catalog.enrich_shortlist(row("a", "x"), "tw")["from"], "other")
        self.assertEqual(catalog.enrich_shortlist({"name": "x"}, "tw")["from"], "main")
        self.assertIsNone(catalog.enrich_shortlist(row("a", "x"), "tw")["online_booking"])
        self.assertEqual(catalog.search(QUERY), ["main"])
        self.assertEqual(catalog.menus(row("a", "x"), "tw", {}), {})
        self.assertFalse(hasattr(catalog, "landmark"))


class Paged(Fake):
    """A provider whose list has several pages. An error in place of a page is raised."""

    def __init__(self, *pages, gate=None):
        super().__init__()
        self.pages, self.gate, self.asked = pages, gate, []

    def listing_page(self, query, page):
        self.asked.append(page)
        if page > 1 and self.gate:
            self.gate.wait(5)
        found = self.pages[page - 1]
        if isinstance(found, Exception):
            raise found
        return [dict(r) for r in found], len(self.pages)


class RoutedTest(TestCase):
    def test_a_platform_without_free_times_does_not_stop_the_search(self):
        class Seats:
            def availability_slots(self, row, *_):
                return ["19:00"]

        routed = Routed(Seats(), {"other": object()})
        self.assertEqual(routed.availability_slots({"provider": "main"}, "2027-01-15"), ["19:00"])
        with self.assertRaises(ValueError):  # the callers take it as unknown
            routed.availability_slots({"provider": "other"}, "2027-01-15")


class LaterPagesTest(TestCase):
    def sources(self, catalog, skip=()):
        others = OtherSources({"a": catalog}, QUERY, skip=skip, page_gap=0)
        self.addCleanup(lambda: catalog.gate and catalog.gate.set())
        return others

    def names(self, others):
        return [r["name"] for r in others.new_places([])]

    def finish(self, others, count):
        deadline = time.monotonic() + 2
        while len(self.names(others)) < count and time.monotonic() < deadline:
            time.sleep(0.01)

    def test_the_first_page_is_used_while_the_rest_is_read(self):
        others = self.sources(Paged([row("a", "山田屋")], [row("a", "川島")], gate=Event()))
        started = time.monotonic()
        self.assertTrue(others.arrived(2))
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual((self.names(others), others.report()["a"]), (["山田屋"], "ok"))

    def test_later_pages_add_places_once_and_stop_at_the_last(self):
        catalog = Paged([row("a", "山田屋")], [row("a", "山田屋"), row("a", "川島")], [row("a", "木村")])
        others = self.sources(catalog)
        self.finish(others, 3)
        self.assertEqual(self.names(others), ["山田屋", "川島", "木村"])
        self.assertEqual(catalog.asked, [1, 2, 3])

    def test_a_first_page_that_was_all_shown_is_not_an_answer_yet(self):
        first = row("a", "山田屋")
        others = self.sources(Paged([first], [row("a", "川島")]), skip=[first["url"]])
        others.arrived(2)
        self.assertEqual([r["name"] for r in others.new_places([], [first["url"]])], ["川島"])

    def test_all_pages_shown_ends_the_wait(self):
        first = row("a", "山田屋")
        others = self.sources(Paged([first]), skip=[first["url"]])
        started = time.monotonic()
        others.arrived(2)
        self.assertLess(time.monotonic() - started, 0.5)

    def test_a_limit_on_a_later_page_stops_and_is_reported(self):
        for error, state in ((status_error("", 429, "wait", None), "paused"), (OSError("down"), "ok")):
            catalog = Paged([row("a", "山田屋")], error, [row("a", "川島")])
            others = self.sources(catalog)
            deadline = time.monotonic() + 1
            while others.report()["a"] != state and time.monotonic() < deadline or len(catalog.asked) < 2:
                time.sleep(0.01)
            time.sleep(0.05)
            self.assertEqual((self.names(others), others.report()["a"], catalog.asked), (["山田屋"], state, [1, 2]))


class WholeRunTest(TestCase):
    """The real command. Tabelog lists twenty invented places; other providers add theirs."""

    run_command = whole.WholeRunTest.run_command

    class Other(Fake):
        def enrich_shortlist(self, row, locale, *, on_photos=None, **_):
            return {"name": row["name"], "url": row["url"], "booking_url": row["url"], "online_booking": True,
                    "courses": [{"name": "特製拉麵套餐", "price_jpy": 3000}], "geo": row["geo"]}

        def availability_slots(self, *_):
            return []

    def go(self, tmp, name, other, *options, tabelog_error=None):
        root = Path(tmp) / name
        root.mkdir()
        beside = ({"tablecheck": other}, {"ikyu": "not_connected"})
        with patch.object(registry, "beside", return_value=beside):
            if tabelog_error:
                with patch.object(tabelog.TabelogCatalog, "search", side_effect=tabelog_error), \
                        patch.object(tabelog.TabelogCatalog, "search_page", side_effect=tabelog_error, create=True):
                    return (*self.run_command(root, "--also", "all", *options), root)
            return (*self.run_command(root, "--also", "all", *options), root)

    def test_summary_keeps_provider_offers_and_spends_course_reads_only_after_delivery(self):
        class Seller(self.Other):
            reads = []
            def courses(self, venue, locale):
                self.reads.append(venue["name"])
                return [{"name":"店家特別套餐","price_jpy":3200}]
        seller=Seller([{**row("tablecheck",f"Shop {i}", HERE),"address":"Test Street"} for i in range(1,21)])
        original=whole.base.OverlapTest.detail
        with TemporaryDirectory() as tmp, patch.object(whole.base.OverlapTest,"detail",
                side_effect=lambda args: {**original(args),"geo":HERE}):
            first,later,_ = self.go(tmp,"offers",seller,"--also-courses")
            def records(delivery):
                return json.loads(Path(delivery["summary"]).read_text())["restaurants"]
            front,back=records(first),records(later)
            self.assertEqual(len(front),5)
            self.assertEqual(len(back),5)
            self.assertCountEqual(seller.reads,[r["name"] for r in back])
            for item in front+back:
                self.assertEqual(item["venue"]["facts"]["address"]["provider"],"tablecheck")
                self.assertEqual(item["address"],"Test Street")
                self.assertEqual(item["venue"]["offers"][1].get("courses"),
                                 None if item in front else [{"name":"店家特別套餐","price_jpy":3200}])
                self.assertNotIn("店家特別套餐",str(item["courses"]))

    def test_other_booking_pages_are_looked_for_before_the_final_order(self):
        # A shop page can take longer than the short wait at the end.
        started, asked, early = Event(), [], []
        matches, choice = OtherSources.matches, enrichment.combined_choice

        def looked(sources, row, *args, **kwargs):
            asked.append(row["name"])
            started.set()
            return matches(sources, row, *args, **kwargs)

        def chosen(*args, **kwargs):
            early.append(started.wait(2))
            return choice(*args, **kwargs)
        with TemporaryDirectory() as tmp, patch.object(OtherSources, "matches", looked), \
                patch.object(enrichment, "combined_choice", chosen):
            first, _, _ = self.go(tmp, "a", self.Other([row("tablecheck", "川島", HERE)]))
        self.assertTrue(early[0])
        self.assertEqual(len(asked), len(set(asked)))
        self.assertLessEqual({r["name"] for r in first["restaurants"]}, set(asked))

    def test_a_full_list_keeps_its_ten_and_names_the_rest(self):
        with TemporaryDirectory() as tmp:
            first, later, _ = self.go(tmp, "a", self.Other([row("tablecheck", "川島", HERE)]))
            self.assertEqual({r["provider"] for r in first["restaurants"] + later["restaurants"]}, {"tabelog"})
            self.assertEqual(first["sources"], {"tablecheck": "ok", "ikyu": "not_connected"})
            self.assertEqual([r["name"] for r in first["elsewhere"]], ["川島"])

    def ranked_with(self, page, **listed):
        """Card order when one Hot Pepper place of three is read before the choice and its page says `page`."""
        class Paged(self.Other):
            def enrich_shortlist(self, r, locale, **kwargs):
                # Without courses, so that only the rating differs and not a price.
                return {**super().enrich_shortlist(r, locale, **kwargs), "courses": [], **page}

        rows = [{**row("hotpepper", "佐藤", HERE), "area_genre": "上野 / 拉麵", **listed}]
        beside = ({"hotpepper": Paged(rows)}, {})
        with TemporaryDirectory() as tmp, patch.object(registry, "beside", return_value=beside):
            root = Path(tmp) / "a"
            root.mkdir()
            first, _ = self.run_command(root, "--also", "all")
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        names = [r["name"] for r in first["restaurants"]]
        self.assertEqual([c["name"] for c in asked][:5], names)
        return names

    def test_a_rating_that_only_the_page_shows_moves_the_place_up_before_the_choice(self):
        plain = self.ranked_with({})
        self.assertLess(self.ranked_with({"rating": 4.5, "reviews": 1100}).index("佐藤"), plain.index("佐藤"))

    def test_a_rating_on_the_page_does_not_lift_another_cuisine(self):
        found = self.ranked_with({"rating": 4.5, "reviews": 1100}, area_genre="上野 / 日本料理")
        self.assertNotIn("佐藤", found)

    def test_when_tabelog_is_down_the_others_answer(self):
        rows = [row("tablecheck", n, HERE) for n in ("川島", "木村", "佐藤", "高橋", "中村", "小林", "加藤")]
        rows[6]["hero_photo_url"] = "https://imgfp.hotp.jp/a.jpg"
        with TemporaryDirectory() as tmp:
            self.later = None
            first, later, root = self.go(tmp, "a", self.Other(rows), tabelog_error=status_error("", 403, "no", None))
            self.assertEqual(len(first["restaurants"]), 5)
            self.assertEqual([r["rank"] for r in later["restaurants"]], [6, 7])
            self.assertEqual({r["quality_band"] for r in first["restaurants"]}, {"unrated"})
            self.assertTrue(all(r["online_booking"] for r in first["restaurants"]))
            self.assertEqual(first["sources"]["tabelog"], "limited")
            self.assertEqual(first["restaurants"][0]["name"], "加藤")  # the listing with a photo leads
            card = Path(first["cards"][0]).read_text(encoding="utf-8")
            self.assertIn("Tabelog 評分未查到", card)
            self.assertIn('aria-label="TableCheck', card)
            self.assertNotIn("★ -", card)
            self.assertNotIn("上野站", card)  # a district, not a station
            again, _, _ = self.go(tmp, "b", self.Other(rows), "--skip-shown", str(root / "host"),
                                  tabelog_error=status_error("", 403, "no", None))
            self.assertFalse({r["name"] for r in again["restaurants"]} & {r["name"] for r in first["restaurants"]})
