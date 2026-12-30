"""One choice covers ranks 1-10. Five cards are delivered first, then the rest."""
from argparse import Namespace
from pathlib import Path
import json
import sys
import time
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_host_latency as base
from tabetai.application.host import card_assist
from tabetai.application.host.host_exchange import RunFailed, check_reply, finish, next_cards, shown_before
from tabetai.application.integration.combined import OtherSources
from tabetai.application.recommendation import recommend
from tabetai.ports.catalog import SearchQuery
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.adapters import tabelog


class Host:
    """Answers with `pick(decision)` and records everything it was asked."""

    def __init__(self, pick):
        self.pick, self.asked = pick, {}

    def publish(self, name, data):
        self.asked[name] = data

    def receive(self, name, limit):
        if name == "reply" and "decision" in self.asked:
            decision = self.asked["decision"]
            ids = self.pick(decision)
            read = {c["id"] for c in decision["candidates"] if c.get("reviews_sample")}
            return {"selection": ids, "translations": {},
                    "summaries": {str(i): f"Shop {i + 1} 好吃" for i in ids[:decision["show"]] if i in read}}
        asked = self.asked["text"]
        out = [k for k, v in asked["summaries"].items() if (v.get("diet") or {}).get("allergy")]
        keep = [k for k in asked["summaries"] if k not in out][:asked.get("show")]
        return {"summaries": {k: f"補寫 {asked['summaries'][k]['name']}" for k in keep}, "translations": {},
                **({"leave_out": out} if "show" in asked else {})}


def shops(*numbers):
    """Choose by name: a spare that loads first is listed before the others, so ids can change."""
    return lambda d: [next(c["id"] for c in d["candidates"] if c["name"] == f"Shop {n}") for n in numbers]


class PassCase(TestCase):
    def run_pass(self, host, *, shops=20, detail=None, out=None, chosen=None, first_rank=1, rows=None,
                 prepare_photos=None, search=None, others=None, google=None, **options):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        read = []

        def details(args):
            read.append(int(args.url.rstrip("/").rsplit("/", 1)[1]))
            return (detail or base.OverlapTest.detail)(args)

        args = Namespace(**dict(dict(
            area="Ueno", genre="ramen", keyword=None, limit=5, lang="zh-TW", locale="tw", date=None, time=None,
            people=2, meal=None, budget=None, out_dir=out or tmp.name, regional_alternatives=True,
            muse_once=chosen is None, next_batch=chosen is None, muse_assist=True), **options))
        catalog = tabelog.TabelogCatalog(
            search_fn=search or (lambda q: {"results": rows or [base.row(i) for i in range(1, shops + 1)], "has_next": False}),
            detail_fn=details)
        with patch.object(catalog, "menus", side_effect=base.OverlapTest.menus):
            result = recommend(args, selector=(lambda _: self.fail("extra call")) if chosen is None else None,
                               assist=host, catalog=catalog, render_card=_render_card,
                               write_compare=_write_compare, chosen=chosen, first_rank=first_rank,
                               prepare_photos=prepare_photos, others=others, google=google)
        return result, read


class NextFiveTest(PassCase):
    def test_list_order_offers_what_it_can_reach_and_a_wish_offers_everything(self):
        host = Host(lambda d: list(range(d["count"])))
        self.run_pass(host, shops=30)
        offered = host.asked["decision"]["candidates"]
        self.assertEqual([c["name"] for c in offered], [f"Shop {n}" for n in range(1, 16)])
        self.assertCountEqual([c["id"] for c in offered], range(15))
        for left_out in ("reputation", "available_times"):
            self.assertNotIn(left_out, offered[0])
        host = Host(lambda d: list(range(d["count"])))
        self.run_pass(host, shops=30, wish="quiet, with my parents")
        self.assertEqual(len(host.asked["decision"]["candidates"]), 30)

    def test_the_second_five_are_the_chosen_ones_with_and_without_a_cuisine(self):
        rows = [base.row(i) for i in (14, 11, 17, 9, 12)]
        for genre in ("ramen", None):
            result, _ = self.run_pass(Host(None), chosen=[dict(row) for row in rows], first_rank=6, genre=genre)
            self.assertEqual([r["name"] for r in result["restaurants"]], [row["name"] for row in rows], genre)

    def test_late_sixth_detail_keeps_list_order_and_selection_identity(self):
        release = Event()

        def detail(args):
            if int(args.url.rstrip("/").rsplit("/", 1)[1]) == 6:
                release.wait(3)
            return base.OverlapTest.detail(args)

        def pick(decision):
            release.set()
            return [c["id"] for c in decision["candidates"][:decision["count"]]]

        host = Host(pick)
        try:
            result, _ = self.run_pass(host, shops=30, detail=detail)
        finally:
            release.set()
        offered = host.asked["decision"]["candidates"]
        self.assertEqual([c["name"] for c in offered[5:7]], ["Shop 6", "Shop 7"])
        self.assertEqual([r["name"] for r in result["next_rows"][:2]], ["Shop 6", "Shop 7"])

    def test_a_place_whose_booking_page_has_a_seat_is_offered_first(self):
        def found(times, **options):
            partner = SimpleNamespace(
                counterpart=lambda place, *_: {"url": place["name"], "name": place["name"]} if place["name"] == "Shop 4" else None,
                seats=lambda *_: times)
            others = OtherSources({}, SearchQuery(area="Ueno"), partners={"inline": partner})
            host = Host(lambda d: list(range(d["count"])))
            with patch.object(tabelog.TabelogCatalog, "availability_slots", return_value=[]), \
                    patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={}):
                result, _ = self.run_pass(host, others=others, **options)
            return host.asked["decision"]["candidates"][0]["name"], result["restaurants"][0]

        visit = {"date": "2099-01-05", "time": "19:00", "availability_days": 1}
        name, card = found(["18:30", "19:00"], **visit)
        self.assertEqual((name, card["availability_7d"][0]["provider"]), ("Shop 4", "inline"))
        self.assertEqual(found(["21:00"], **visit)[0], "Shop 1")
        self.assertEqual(found(["19:00"])[0], "Shop 1")

    def test_partners_are_asked_while_the_host_decides_and_only_once(self):
        asked, started = [], Event()

        def counterpart(place, *_):
            asked.append(place["name"])
            if len(asked) == 5:
                started.set()

        others = OtherSources({}, SearchQuery(area="Ueno"), partners={"inline": SimpleNamespace(counterpart=counterpart)})
        host = Host(lambda d: self.assertTrue(started.wait(5)) or list(range(d["count"])))
        self.run_pass(host, others=others)
        self.assertEqual(sorted(asked), [f"Shop {n}" for n in range(1, 6)])

    def test_a_place_below_the_ones_read_comes_first_when_only_it_has_a_seat(self):
        def seats(*with_seat, fail=()):
            asked = []

            def times(page, *_):
                asked.append(page["name"])
                if page["name"] in fail:
                    raise OSError("booking page down")
                return ["19:00"] if page["name"] in with_seat else []

            partner = SimpleNamespace(counterpart=lambda place, *_: {"url": place["name"], "name": place["name"]}, seats=times)
            others = OtherSources({}, SearchQuery(area="Ueno"), partners={"inline": partner})
            host = Host(lambda d: list(range(d["count"])))
            with patch.object(tabelog.TabelogCatalog, "availability_slots", return_value=[]), \
                    patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={}), \
                    patch.object(OtherSources, "sells_seats", return_value=True):
                result, read = self.run_pass(host, others=others, date="2099-01-05", time="19:00", availability_days=1)
            return [card["name"] for card in result["restaurants"]], read, asked

        names, read, asked = seats("Shop 9")
        self.assertEqual((names[0], len(names)), ("Shop 9", 5))
        self.assertIn(9, read)
        self.assertNotIn(10, read)  # no seat, so its page is not worth a read
        self.assertLessEqual(len(set(asked)), 15)
        self.assertEqual(seats("Shop 2", fail=("Shop 9",))[0][0], "Shop 2")
        # Places already read that have a seat fill the cards, so nothing further down is needed.
        self.assertNotIn("Shop 9", seats(*(f"Shop {n}" for n in (1, 2, 3, 4, 5, 9)))[0])

    def test_unsure_places_stay_as_gaps_when_few_surely_fit(self):
        rows = [{"id": n, "category": "ramen" if n < 11 else "unclear"} for n in range(40)]
        self.assertEqual(len(card_assist.in_reach(rows, 10, "ramen", 7)), 15)
        self.assertEqual(len(card_assist.in_reach(rows, 2, "ramen", 9)), 9)

    def test_every_reachable_restaurant_is_offered_but_only_seven_are_read_first(self):
        host = Host(shops(*range(1, 11)))
        result, read = self.run_pass(host)
        decision = host.asked["decision"]
        self.assertIn("scan in list order", decision["task"])
        self.assertIn("stop at `count`", decision["task"])
        self.assertNotIn("best first", decision["task"])
        # The program matched these labels already, so only the others need judging.
        self.assertIn("A category equal to `genre` already fits: take it without checking", decision["task"])
        self.assertNotIn("check every place", decision["task"])
        self.assertIn("With `needs`, check every place", card_assist.TASK_NEEDS)
        self.assertEqual((len(decision["candidates"]), decision["count"], decision["show"]), (15, 10, 5))
        self.assertEqual(sorted(read), list(range(1, 8)))
        self.assertNotIn("text", host.asked)
        self.assertEqual([r["rank"] for r in result["restaurants"]], [1, 2, 3, 4, 5])
        self.assertEqual([r["name"] for r in result["next_rows"]], [f"Shop {i}" for i in range(6, 11)])

    def test_host_may_leave_out_unsuitable_restaurants(self):
        result, _ = self.run_pass(Host(shops(1, 2, 3, 4, 5, 7)))
        self.assertEqual([r["name"] for r in result["next_rows"]], ["Shop 7"])
        result, _ = self.run_pass(Host(lambda d: [0, 1, 2, 3, 4]))
        self.assertEqual(result["next_rows"], [])

    def test_unread_choice_in_the_first_five_is_read_and_summarized(self):
        host = Host(lambda d: [14, 0, 1, 2, 3, 4])
        result, read = self.run_pass(host)
        self.assertIn(15, read)
        self.assertEqual(list(host.asked["text"]["summaries"]), ["1"])
        self.assertEqual([(r["name"], r["review_summary"]) for r in result["restaurants"][:2]],
                         [("Shop 15", "補寫 Shop 15"), ("Shop 1", "Shop 1 好吃")])

    def test_unreadable_choice_is_replaced_by_the_next_one(self):
        def detail(args):
            if "/00000016/" in args.url:
                raise OSError("page unavailable")
            return base.OverlapTest.detail(args)

        host = Host(lambda d: [15, *shops(1, 2, 3, 4, 5, 6)(d)])
        result, _ = self.run_pass(host, detail=detail)
        self.assertEqual([r["name"] for r in result["restaurants"]], [f"Shop {i}" for i in range(1, 6)])
        self.assertEqual(result["restaurants"][4]["review_summary"], "補寫 Shop 5")
        self.assertEqual([r["name"] for r in result["next_rows"]], ["Shop 6"])

    def test_restaurants_below_three_stars_are_left_out_when_enough_remain(self):
        rows = [base.row(i) for i in range(1, 9)] + [dict(base.row(9), rating=2.9)]
        host = Host(lambda d: list(range(d["show"])))
        self.run_pass(host, rows=rows)
        self.assertEqual(len(host.asked["decision"]["candidates"]), 8)
        self.run_pass(host, rows=rows[-3:])
        self.assertEqual(len(host.asked["decision"]["candidates"]), 3)

    def test_second_pass_keeps_the_choice_and_only_asks_for_text(self):
        first, _ = self.run_pass(Host(shops(1, 2, 3, 4, 5, 10, 8, 9, 6, 7)))
        host = Host(None)
        result, read = self.run_pass(host, chosen=first["next_rows"], first_rank=6)
        self.assertEqual(sorted(read), [6, 7, 8, 9, 10])
        self.assertEqual(list(host.asked), ["text"])
        self.assertEqual(list(host.asked["text"]["summaries"]), ["6", "7", "8", "9", "10"])
        self.assertEqual([(r["rank"], r["name"]) for r in result["restaurants"]],
                         [(6, "Shop 10"), (7, "Shop 8"), (8, "Shop 9"), (9, "Shop 6"), (10, "Shop 7")])
        self.assertEqual(result["restaurants"][0]["review_summary"], "補寫 Shop 10")
        self.assertTrue(result["restaurants"][0]["card_html"].endswith("recommend-card-6.html"))
        self.assertIn("#6", Path(result["restaurants"][0]["card_html"]).read_text(encoding="utf-8"))


class SearchAgainTest(PassCase):
    def test_places_already_shown_do_not_come_back(self):
        first, _ = self.run_pass(Host(lambda d: list(range(d["count"]))))
        shown = [r["url"] for r in first["restaurants"]]
        host = Host(lambda d: list(range(d["count"])))
        again, read = self.run_pass(host, skip_urls=shown)
        names = [c["name"] for c in host.asked["decision"]["candidates"]]
        self.assertEqual((len(names), names[0]), (15, "Shop 6"))
        self.assertFalse(set(read) & {1, 2, 3, 4, 5})
        self.assertEqual(again["query"]["skipped"], shown)

    def test_the_next_page_is_read_when_the_first_one_was_shown(self):
        pages = {1: [base.row(i) for i in range(1, 21)], 2: [base.row(i) for i in range(21, 31)]}
        asked = []

        def search(query):
            asked.append(query.start_page)
            return {"results": pages.get(query.start_page, []), "has_next": query.start_page == 1}
        host = Host(lambda d: list(range(d["count"])))
        self.run_pass(host, search=search, skip_urls=[r["url"] for r in pages[1]])
        self.assertIn(2, asked)
        self.assertEqual(host.asked["decision"]["candidates"][0]["name"], "Shop 21")

    def test_nothing_new_tells_the_host_what_to_offer(self):
        with self.assertRaisesRegex(ValueError, "already shown") as caught:
            self.run_pass(Host(None), skip_urls=[base.row(i)["url"] for i in range(1, 21)])
        self.assertIn("another area", caught.exception.payload["next_step"])

    def test_a_higher_rating_can_be_asked_for(self):
        rows = [dict(base.row(i), rating=3.3 if i % 2 else 3.7) for i in range(1, 21)]
        host = Host(lambda d: list(range(d["count"])))
        self.run_pass(host, rows=rows, min_rating=3.5)
        self.assertEqual({c["rating"] for c in host.asked["decision"]["candidates"]}, {3.7})

    def test_a_third_round_remembers_the_first(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            summary = {"restaurants": [{"url": "b"}], "query": {"skipped": ["a"]}}
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            (run / "delivery.json").write_text(json.dumps({"summary": str(run / "summary.json")}), encoding="utf-8")
            self.assertEqual(shown_before([run]), ["b", "a"])
            with self.assertRaisesRegex(ValueError, "finished run"):
                shown_before([run / "missing"])


class HostJudgesTest(PassCase):
    """The program gathers evidence. The host decides what fits the user."""

    def mixed(self):
        rows = [base.row(i) for i in range(1, 9)]
        rows.append(dict(base.row(9), name="四川擔擔麵", area_genre="湯島站 40m / 担担麵", rating=3.99))
        rows.append(dict(base.row(10), name="Dorayaki", area_genre="湯島站 50m / 日式點心", rating=3.98))
        rows.append(dict(base.row(11), name="Low", area_genre="湯島站 50m / 担担麵", rating=2.9))
        return rows

    def test_unmatched_labels_reach_the_host_last_instead_of_being_removed(self):
        host = Host(lambda d: [next(c["id"] for c in d["candidates"] if c["name"] == "四川擔擔麵"), 0, 1, 2, 3])
        result, read = self.run_pass(host, rows=self.mixed())
        offered = host.asked["decision"]["candidates"]
        self.assertEqual([(c["name"], c["category"]) for c in offered[8:]],
                         [("四川擔擔麵", "unclear"), ("Dorayaki", "unclear")])
        self.assertIn("担担麵", offered[8]["area_genre"])
        self.assertIn("whatever its rating", host.asked["decision"]["task"])
        self.assertNotIn(10, read)
        self.assertEqual(result["restaurants"][0]["name"], "四川擔擔麵")
        self.assertIsNone(result["restaurants"][0]["regional_dish"])

    def test_needs_come_with_evidence_and_menus(self):
        def menus(venue, locale, info):
            name = "蝦仁拉麵" if venue["id"] == "1" else "蔬菜拉麵"
            return {"menu": [{"name": name, "price_jpy": 1000}], "lunch_menu": [], "_menus_deferred": False}

        host = Host(lambda d: [1, 2])
        with patch.object(base.OverlapTest, "menus", staticmethod(menus)):
            result, _ = self.run_pass(host, allergy="shrimp", prefer="vegetarian")
        decision = host.asked["decision"]
        self.assertEqual(decision["needs"], {"allergy": ["shrimp"], "preferences": ["vegetarian"]})
        self.assertEqual(decision["least"], 1)
        first, second = decision["candidates"][:2]
        self.assertEqual(first["diet"]["allergy"][0]["level"], "direct")
        self.assertEqual(first["dishes"]["conflict"], {"蝦仁拉麵": ["shrimp", "vegetarian"]})
        self.assertNotIn("allergy", second["diet"])
        self.assertNotIn("diet", decision["candidates"][7])
        self.assertIn("not proof of safety", decision["task"])
        self.assertEqual([r["name"] for r in result["restaurants"]], ["Shop 2", "Shop 3"])
        self.assertEqual(result["expected"], 2)

    def test_requests_without_needs_stay_small(self):
        host = Host(lambda d: list(range(5)))
        self.run_pass(host)
        decision = host.asked["decision"]
        self.assertEqual((decision["least"], "needs" in decision), (5, False))
        self.assertFalse(any("diet" in c or "menu" in c for c in decision["candidates"]))


class DishesTest(TestCase):
    def dishes(self, **info):
        from tabetai.application.dietary import dishes
        return dishes(info, Namespace(allergy="shrimp", avoid="lamb", no_raw=False, prefer=None))

    def test_one_conflicting_dish_does_not_condemn_the_place(self):
        found = self.dishes(menu=[{"name": n} for n in ("蝦仁拉麵", "雞白湯拉麵", "羊肉串", "煎餃")])
        self.assertEqual(found["conflict"], {"蝦仁拉麵": ["shrimp"], "羊肉串": ["lamb"]})
        self.assertEqual((found["no_conflict_found"], found["totals"]), (["雞白湯拉麵", "煎餃"], [2, 2]))

    def test_a_course_is_judged_by_the_dishes_it_lists(self):
        found = self.dishes(courses=[{"name": "おまかせコース", "summary": "【前菜】\n蝦仁沙拉", "summary_original": "海老のサラダ"},
                                     {"name": "季節のコース", "summary": "【前菜】\n豆腐"}])
        self.assertEqual(found["conflict"], {"おまかせコース": ["shrimp"]})
        self.assertEqual(found["no_conflict_found"], ["季節のコース"])

    def test_a_review_warns_of_an_ingredient_it_names_in_no_known_dish(self):
        found = self.dishes(reviews_recent=[{"title": "桜エビの香りがすごい", "excerpt": "ラム肉も大根も新鮮。ドラムの音が響く"}])
        self.assertEqual(found["conflict"], {"桜エビ": ["shrimp"], "ラム肉": ["lamb"]})
        self.assertNotIn("大根", found.get("no_conflict_found", []))

    def test_reviews_name_dishes_when_the_menu_is_missing(self):
        found = self.dishes(reviews_recent=[{"title": "人生第一名的口水雞", "excerpt": "排隊買食券，也點了豚骨拉麵和天婦羅"}])
        self.assertEqual(found["review_titles"], ["人生第一名的口水雞"])
        self.assertTrue(any("拉麵" in d for d in found["no_conflict_found"]))
        self.assertIn("天婦羅", found["no_conflict_found"])
        self.assertFalse({"排隊", "食券"} & set(found["no_conflict_found"]))

    def test_a_chinese_review_warns_of_a_refused_ingredient(self):
        from tabetai.application.dietary import dishes
        found = dishes({"reviews_recent": [{"title": "蘑菇和抱子甘藍都很新鮮"}]},
                       Namespace(allergy=None, avoid="蘑菇", no_raw=False, prefer=None))
        self.assertEqual(found["conflict"], {"蘑菇": ["蘑菇"]})

    def test_only_places_built_around_refused_food_are_removed(self):
        from tabetai.application.dietary import built_around
        args = Namespace(allergy=None, avoid="lamb,beef", no_raw=False, prefer=None)
        def check(labels, name="Shop"):
            return built_around({"name": name, "area_genre": "上野站 1m / " + labels}, args)
        self.assertTrue(check("成吉思汗"))
        self.assertFalse(check("成吉思汗, 居酒屋"))
        self.assertFalse(check("燒肉"))
        self.assertFalse(check("拉麵", name="羊肉太郎"))


class SparesTest(PassCase):
    """Places that fail the menu check are replaced in the same reply that writes the text."""

    def shrimp_at(self, *ids):
        def menus(venue, locale, info):
            name = "蝦仁拉麵" if int(venue["id"]) in ids else "蔬菜拉麵"
            return {"menu": [{"name": name, "price_jpy": 1000}], "lunch_menu": [], "_menus_deferred": False}
        return patch.object(base.OverlapTest, "menus", staticmethod(menus))

    def test_next_five_stay_five_when_a_menu_conflicts(self):
        with self.shrimp_at(8, 10):
            first, _ = self.run_pass(Host(lambda d: list(range(d["count"]))), allergy="shrimp")
            self.assertEqual(len(first["next_rows"]), 8)
            host = Host(None)
            result, read = self.run_pass(host, allergy="shrimp", chosen=first["next_rows"], first_rank=6,
                                         continues=True)
        self.assertEqual(sorted(read), list(range(6, 14)))
        self.assertEqual((host.asked["text"]["show"], host.asked["text"]["needs"]), (5, {"allergy": ["shrimp"]}))
        self.assertEqual([(r["rank"], r["name"]) for r in result["restaurants"]],
                         [(6, "Shop 6"), (7, "Shop 7"), (8, "Shop 9"), (9, "Shop 11"), (10, "Shop 12")])
        self.assertEqual(result["restaurants"][2]["review_summary"], "補寫 Shop 9")
        self.assertFalse(any(r["diet"].get("allergy") for r in result["restaurants"]))

    def test_first_five_stay_five_when_an_unread_choice_conflicts(self):
        host = Host(lambda d: [0, 1, 2, 9, 10, 11, 12, 3])
        with self.shrimp_at(10):
            result, read = self.run_pass(host, allergy="shrimp")
        self.assertEqual([r["name"] for r in result["restaurants"]],
                         ["Shop 1", "Shop 2", "Shop 3", "Shop 11", "Shop 12"])
        self.assertEqual([r["review_summary"][:2] for r in result["restaurants"]], ["Sh"] * 3 + ["補寫"] * 2)
        self.assertEqual([r["name"] for r in result["next_rows"]], ["Shop 13", "Shop 4"])

    def test_unchecked_places_never_fill_a_gap(self):
        host = Host(lambda d: [0, 1, 2, 8, 9, 10, 11, 12])
        with self.shrimp_at(9, 10, 11, 12):
            result, read = self.run_pass(host, allergy="shrimp")
        self.assertEqual([r["name"] for r in result["restaurants"]], ["Shop 1", "Shop 2", "Shop 3"])
        self.assertNotIn(13, read)
        self.assertEqual([r["name"] for r in result["next_rows"]], ["Shop 13"])

    def test_decision_waits_for_spares_only_when_diet_may_need_them(self):
        def offered(**options):
            leaders_only = Event()

            def detail(args):
                if int(args.url.rstrip("/").rsplit("/", 1)[1]) in (6, 7):
                    leaders_only.wait(1 if options else 5)
                return base.OverlapTest.detail(args)

            host = Host(lambda d: leaders_only.set() or list(range(d["count"])))
            self.run_pass(host, detail=detail, **options)
            return [c["id"] for c in host.asked["decision"]["candidates"] if c.get("reviews_sample")]

        started = monotonic()
        self.assertEqual(offered(), [0, 1, 2, 3, 4])
        self.assertLess(monotonic() - started, 3)  # both spares were still loading
        self.assertGreater(len(offered(allergy="shrimp")), 5)

    def test_spares_get_photos_only_when_they_are_chosen(self):
        def photographed(pick):
            prepared = []
            detail = lambda args: {**base.OverlapTest.detail(args),
                                   "hero_photo_urls": [args.url + f"{n}.jpg" for n in range(5)]}
            _, read = self.run_pass(Host(pick), detail=detail, prepare_photos=prepared.append)
            self.assertEqual(sorted(read), list(range(1, 8)))
            return {int(url.rsplit("/", 2)[1]) for urls in prepared for url in urls}

        self.assertEqual(photographed(lambda d: list(range(10))), {1, 2, 3, 4, 5})
        self.assertEqual(photographed(shops(1, 2, 3, 4, 6, 7, 8, 9, 10, 11)), {1, 2, 3, 4, 5, 6})

    def test_host_answers_at_once_only_when_nothing_needs_judging(self):
        def task(**options):
            host = Host(lambda d: list(range(d["count"])))
            self.run_pass(host, **options)
            return host.asked["decision"]["task"]

        self.assertTrue(task().endswith(card_assist.AT_ONCE))
        self.assertNotIn(card_assist.AT_ONCE, task(allergy="shrimp"))
        # Nine matches cannot fill ten places, so the host has to look at the rest.
        self.assertNotIn(card_assist.AT_ONCE, task(rows=[
            {**base.row(i), **({} if i < 10 else {"area_genre": "Ueno Station 100m / Dorayaki"})} for i in range(1, 21)]))
        wished = task(wish="帶爸媽，不要觀光客店")
        self.assertNotIn(card_assist.AT_ONCE, wished)
        self.assertNotIn("Do not re-rank", wished)
        self.assertIn("`wish` is what else the user said", wished)
        skill = (Path(__file__).resolve().parents[1] / "integrations/muse/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("If `task` says to send at once", skill)
        self.assertIn("Think first when the user said more", skill)
        self.assertIn("--wish", skill)
        self.assertIn("make call 1 your very next action", skill)

    def test_the_words_of_the_user_reach_the_choice(self):
        host = Host(lambda d: [9, *range(9)])
        self.run_pass(host, wish=" 帶爸媽，\n不要觀光客店 ")
        self.assertEqual(host.asked["decision"]["wish"], "帶爸媽， 不要觀光客店")
        plain = Host(lambda d: list(range(d["count"])))
        self.run_pass(plain)
        self.assertNotIn("wish", plain.asked["decision"])

    def test_leading_places_get_what_their_reviews_say(self):
        rows = [{"url": f"u{i}", **({"provider": "ikyu"} if i == 1 else {})} for i in range(20)]

        def read(url, words):
            if url == "u2":
                raise OSError("slow")
            return {"read": 20, "said": [f"{url} {words[0]}"]}

        card_assist.add_mentions(rows, card_assist.start_mentions(rows, ["觀光客"], read))
        self.assertEqual(rows[0]["said"], ["u0 觀光客"])
        # Another platform and a failed page stay unread.
        self.assertEqual([i for i, row in enumerate(rows) if "said" in row], [0, *range(3, 13)])

    def test_the_reason_for_a_choice_reaches_its_card(self):
        said = lambda self, url, locale, words: {"read": 20, "said": [f"{url[-3:]}當地人常去"]}  # noqa: E731
        host = Host(lambda d: [8, *range(8)])  # the ninth place was not read before the choice
        with patch.object(tabelog.TabelogCatalog, "review_mentions", said):
            result, _ = self.run_pass(host, wish="不要觀光客店", look_for="當地")
        decision = host.asked["decision"]
        self.assertIn(card_assist.TASK_SAID, decision["task"])
        self.assertEqual(sum("said" in c for c in decision["candidates"]), card_assist.MENTIONS)
        self.assertIn("當地人常去", str(host.asked["text"]["summaries"]))
        self.assertTrue(any(row.get("said") for row in result["next_rows"]))

    def test_reviews_that_arrive_while_a_wish_is_looked_up_are_used(self):
        def said(self, url, locale, words):
            time.sleep(2.0)
            return {"read": 20, "said": []}

        def reviews(venue, locale, page):  # later than a choice without a wish would wait
            time.sleep(1.7)
            return [{"rating": 4, "excerpt": f"餐點很好吃{n}", "author": str(n), "visited": "2099/01"} for n in range(20)]

        host = Host(lambda d: list(range(d["count"])))
        with patch.object(tabelog.TabelogCatalog, "review_mentions", said), \
                patch.object(tabelog.TabelogCatalog, "review_pages", lambda self, venue: 1), \
                patch.object(tabelog.TabelogCatalog, "reviews_on", staticmethod(reviews)):
            self.run_pass(host, wish="不要觀光客店", look_for="當地")
        self.assertIn("reviews_basis", host.asked["decision"]["candidates"][0])

    def test_what_the_shop_states_reaches_the_choice_only_when_asked(self):
        stated = {"service_charge_note": "お通し代 500円", "services": "有多語言服務人員（英語）", "remarks": ""}
        self.assertEqual(card_assist.facts_of(stated), {"charge": "お通し代 500円", "services": "有多語言服務人員（英語）"})
        self.assertLessEqual(len(card_assist.facts_of({"hours": "字" * 900})["hours"]), 140)
        read = tabelog.TabelogCatalog.detail
        with patch.object(tabelog.TabelogCatalog, "detail", lambda *a, **k: {**read(*a, **k), **stated}):
            for options, asked in (({"wish": "想知道小菜費"}, True), ({"prefer": "private_room"}, True), ({}, False)):
                host = Host(lambda d: [8, *range(8)])  # the ninth place was not read before the choice
                self.run_pass(host, **options)
                decision = host.asked["decision"]
                with self.subTest(options):
                    self.assertEqual(card_assist.TASK_FACTS in decision["task"], asked)
                    self.assertEqual("お通し代 500円" in str(decision["candidates"]), asked)
                    self.assertEqual("お通し代 500円" in str(host.asked["text"]["summaries"]), asked)
                    self.assertEqual(card_assist.TASK_FACTS in host.asked["text"]["task"], asked)

    def test_only_words_worth_searching_are_used(self):
        words = card_assist.words_of(Namespace(look_for=" 觀光客，外國,x,Tourist,觀光客"))
        self.assertEqual(words, ["觀光客", "外國", "tourist"])
        self.assertEqual(card_assist.words_of(Namespace()), [])

    def test_unclear_cuisine_is_settled_by_dishes(self):
        rows = [base.row(i) for i in range(1, 9)] + [dict(base.row(9), name="阿吽", area_genre="湯島站 1m / 担担麵")]
        host = Host(lambda d: [8, 0, 1, 2, 3, 4, 5])
        result, _ = self.run_pass(host, rows=rows)
        self.assertEqual(host.asked["text"]["summaries"]["1"]["dishes"]["no_conflict_found"], ["招牌拉麵"])
        self.assertEqual([r["name"] for r in result["restaurants"]], ["阿吽", "Shop 1", "Shop 2", "Shop 3", "Shop 4"])

    def test_nothing_left_is_an_error_not_an_unsafe_card(self):
        first, _ = self.run_pass(Host(lambda d: list(range(7))), allergy="shrimp")
        with self.shrimp_at(6, 7), self.assertRaisesRegex(ValueError, "None of the remaining"):
            self.run_pass(Host(None), allergy="shrimp", chosen=first["next_rows"], first_rank=6, continues=True)

    def test_searches_without_needs_read_no_spares(self):
        host = Host(lambda d: list(range(d["count"])))
        first, _ = self.run_pass(host)
        self.assertEqual((host.asked["decision"]["count"], len(first["next_rows"])), (10, 5))


class DietaryMemoryTest(TestCase):
    def load(self, data, **options):
        from tabetai.application.dietary import apply_memory
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            if data is not None:
                path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            args = Namespace(**dict(dict(allergy=None, avoid=None, no_raw=False, prefer=None,
                                         prefer_vegetarian=False, prefer_view=False), **options))
            apply_memory(args, path)
            return args

    def test_active_entries_become_needs(self):
        entries = [
            {"type": "allergy", "ingredient": "shrimp", "scope": "long_term", "status": "active"},
            {"type": "dislike", "ingredient": "lamb", "status": "active"},
            {"type": "religious_ethical", "ingredient": "vegetarian", "person": "user"},
            {"type": "no_raw", "status": "active"},
            {"type": "dislike", "ingredient": "beef", "status": "removed"}]
        for shape in (entries, {"entries": entries}):
            args = self.load(shape, allergy="peanut")
            self.assertEqual((args.allergy, args.avoid, args.no_raw, args.prefer_vegetarian),
                             ("peanut,shrimp", "lamb", True, True))
            self.assertEqual(args.saved_needs, [])

    def test_uncertain_entries_are_left_for_the_host(self):
        entries = [{"type": "allergy", "ingredient": "egg", "person": "companion", "status": "active"},
                   {"type": "dislike", "ingredient": "ramen", "scope": "meal", "stated_at": "2099-01-01"},
                   {"type": "other", "ingredient": "alcohol"}]
        args = self.load(entries)
        self.assertIsNone(args.allergy or args.avoid)
        self.assertEqual([e["ingredient"] for e in args.saved_needs], ["egg", "ramen", "alcohol"])

    def test_missing_memory_is_normal_but_damaged_memory_is_reported(self):
        self.assertEqual(self.load(None).saved_needs, [])
        self.assertEqual(self.load("{oops").saved_needs, [{"error": "Dietary memory could not be read"}])


class HandoffTest(TestCase):
    decision = {"count": 3, "show": 2, "translations": {"1": ["course", "x"]},
                "candidates": [{"id": 0, "reviews_sample": [[4, "x"]], "translate": ["1"]}, {"id": 1}, {"id": 2}]}
    text = {"stage": "text", "summaries": {"6": {"name": "x", "reviews": []}}, "translations": {"1": ["course", "x"]}}

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "next").mkdir()

    def put(self, name, data):
        temporary = self.dir / (name + ".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(self.dir / (name + ".json"))

    def answer(self, reply, then, data):
        """Send a reply while the run publishes what comes after it."""
        waiting = "next/reply" if then.startswith("next/") else "text-reply" if then == "delivery" and (
            self.dir / "text.json").exists() else "reply"

        def run():
            while not (self.dir / (waiting + ".json")).exists():
                pass
            self.put(then, data)

        thread = Thread(target=run)
        thread.start()
        try:
            return finish(self.dir, reply)
        finally:
            thread.join(5)

    def test_reply_may_name_five_to_ten(self):
        for ids in ([0, 1], [1, 0, 2]):
            check_reply(self.decision, {"selection": ids, "summaries": {"0": "ok"}})
        for bad in ({"selection": [0], "summaries": {"0": "ok"}},
                    {"selection": [0, 1], "summaries": {"0": "ok", "1": "unread"}},
                    {"selection": [1, 2, 0], "summaries": {"0": "ranked later"}},
                    {"selection": [1, 2], "summaries": {}, "translations": {"1": "x"}}):
            with self.assertRaises(ValueError, msg=bad):
                check_reply(self.decision, bad)

    def test_leave_out_moves_the_text_to_the_next_place(self):
        from tabetai.application.host.host_exchange import check_text
        asked = {"show": 1, "translations": {}, "summaries": {
            "6": {"reviews": [[4, "x"]]}, "7": {"reviews": [[4, "x"]]}, "8": {"reviews": []}}}
        check_text(asked, {"summaries": {"6": "ok"}})
        check_text(asked, {"summaries": {"7": "ok"}, "leave_out": ["6"]})
        check_text(asked, {"summaries": {}, "leave_out": ["6", "7"]})
        for bad in ({"summaries": {"6": "ok"}, "leave_out": ["6"]}, {"summaries": {"6": "ok"}, "leave_out": ["9"]}):
            with self.assertRaises(ValueError):
                check_text(asked, bad)
        with self.assertRaises(ValueError):
            check_text(self.text, {"summaries": {"6": "ok"}, "leave_out": []})

    def test_strict_needs_may_leave_fewer_than_five(self):
        check_reply(dict(self.decision, least=1), {"selection": [0], "summaries": {"0": "ok"}})

    def test_finish_answers_whatever_is_waiting(self):
        self.put("decision", self.decision)
        asked = self.answer({"selection": [1, 0], "summaries": {"0": "ok"}}, "text", self.text)
        self.assertEqual(asked["stage"], "text")
        with self.assertRaisesRegex(ValueError, "exactly these keys: 6"):
            finish(self.dir, {"summaries": {}})
        done = self.answer({"summaries": {"6": "ok"}}, "delivery", {"stage": "ready", "more": 1})
        self.assertEqual(done["stage"], "ready")
        with self.assertRaisesRegex(ValueError, "Nothing is waiting"):
            finish(self.dir, {"summaries": {}})

        self.put("next/text", self.text)
        self.assertEqual(next_cards(self.dir)["stage"], "text")
        self.answer({"summaries": {"6": "ok"}}, "next/delivery", {"stage": "ready", "cards": ["6"]})
        self.assertEqual(next_cards(self.dir)["cards"], ["6"])

    def test_next_explains_why_there_is_nothing(self):
        with self.assertRaisesRegex(ValueError, "first five"):
            next_cards(self.dir)
        self.put("delivery", {"stage": "ready", "more": 0})
        with self.assertRaisesRegex(ValueError, "No more"):
            next_cards(self.dir)
        self.put("delivery", {"stage": "ready", "more": 5})
        self.put("next/error", {"error": "Timed out waiting for reply"})
        with self.assertRaises(RunFailed):
            next_cards(self.dir)
