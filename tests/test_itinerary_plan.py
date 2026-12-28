"""The itinerary pipeline with every lookup faked. All shops and trips are invented."""
from datetime import date
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from tabetai.application import itinerary as pipeline

TODAY = date(2030, 1, 1)
OPEN = "月・火・水・木・金・土・日\n11:00 - 22:00"
GION, ARASHIYAMA = {"lat": 35.0037, "lng": 135.7788}, {"lat": 35.0153, "lng": 135.6777}
AREAS = {"祇園": GION, "嵐山": ARASHIYAMA}


class Fake:
    """Shops by area. `rows[area]` is the ranked answer, `named` the answer of a name search."""

    def __init__(self, rows=None, named=None, pages=None, seats=None, why=None):
        self.rows, self.named, self.pages, self.seats = rows or {}, named or {}, pages or {}, seats or {}
        self.requests, self.kinds, self.why, self.asked = [], {}, why, []

    def position(self, name): return AREAS.get(name)
    def searchable(self, name): return name in AREAS or name == "京都"
    def choices(self, name): return ("日本橋（東京）", "日本橋（大阪）") if name == "日本橋" else ()
    def cuisine(self, text, genre):
        known = {"湯豆腐": "tofu", "抹茶甜點": "matcha", "壽司": "sushi"}
        found = genre or known.get(text)
        return (found, (text,)) if found else None
    def kind(self, row): return row.get("kind")
    def regional(self, area, kind): return (area, kind) == ("嵐山", "tofu")

    def find(self, name, area):
        answer = self.named.get(name, [])
        if isinstance(answer, Exception):
            raise answer
        return {"places": answer, "possible": [] if answer else [{"name": "別の店", "url": "https://example.test/x", "provider": "tabelog"}]}

    def recommend(self, request):
        self.requests.append(request)
        answer = self.rows.get(request.area, [])
        if isinstance(answer, Exception):
            raise answer
        return answer[:request.limit]

    def detail(self, row):
        return {"geo": row.get("geo"), "hours": OPEN, "online_booking": True, **self.pages.get(row["name"], {})}

    def slots(self, row, day, people): return self.seats.get(row["name"], [])

    def seat_state(self, row, day, people, time):
        self.asked.append(row["name"])
        self.asked_time = time
        if isinstance(self.why, Exception):
            raise self.why
        return self.why


def shop(name, kind=None, geo=GION, **more):
    return {"name": name, "url": f"https://example.test/{name}", "provider": "tabelog", "kind": kind, "geo": geo,
            "available_times": ["12:00", "19:00"], **more}


def trip(meals=(), days=1, **more):
    draft = {"dates": {"start": "2030-03-04", "end": f"2030-03-{3 + days:02d}"}, "party": 2, "base_area": "祇園",
             "days": [{"date": "2030-03-04", "meals": list(meals)}]}
    return {**draft, **more}


def run(draft, fake):
    return pipeline.plan(draft, fake, memory="/nonexistent/tabetai.json", today=TODAY)


def meals(found):
    return {stop["id"]: stop for day in found["days"] for stop in day["stops"] if stop["kind"] == "meal"}


def codes(found):
    return [c["code"] for c in found["conflicts"]]


class PlanTests(unittest.TestCase):
    def test_blank_meals_get_different_shops_with_seats_and_a_booking(self):
        fake = Fake({"祇園": [shop(f"架空食堂{n}") for n in "一二三四五"]})
        found = run(trip(days=2), fake)
        placed = meals(found)
        self.assertEqual(4, len(placed))
        self.assertEqual(4, len({m["name"] for m in placed.values()}))
        dinner = placed["2030-03-04/dinner"]
        self.assertEqual({"url": dinner["url"], "provider": "tabelog", "date": "2030-03-04", "time": "19:00", "people": 2}, dinner["booking"])
        self.assertEqual("open", dinner["seat"])
        self.assertEqual("ready", found["status"])
        json.dumps(found)

    def test_every_draft_problem_comes_back_before_any_request(self):
        fake = Fake()
        draft = trip([{"slot": "lunch", "status": "wanted", "cuisine": "謎の料理"}], base_area="日本橋")
        with self.assertRaises(ValueError) as caught:
            run(draft, fake)
        self.assertEqual({"area_has_two_meanings", "unknown_cuisine"}, {e["code"] for e in caught.exception.payload["errors"]})
        self.assertEqual([], fake.requests)

    def test_a_fixed_shop_that_is_not_found_stays_and_is_reported(self):
        found = run(trip([{"slot": "dinner", "status": "fixed", "shop_name": "幻の鮨", "time": "18:30"}]),
                    Fake({"祇園": [shop("架空食堂")]}))
        dinner = meals(found)["2030-03-04/dinner"]
        self.assertEqual(("幻の鮨", "18:30", "fixed"), (dinner["name"], dinner["time"], dinner["source"]))
        self.assertNotIn("booking", dinner)
        missing = next(c for c in found["conflicts"] if c["code"] == "shop_not_found")
        self.assertEqual("別の店", missing["possible"][0]["name"])

    def test_a_wished_shop_moves_to_a_day_it_is_open_and_says_so(self):
        wished = shop("架空の湯豆腐", "tofu")
        fake = Fake({"祇園": [shop("架空食堂一"), shop("架空食堂二"), shop("架空食堂三"), shop("架空食堂四")]}, {"架空の湯豆腐": [wished]},
                    {"架空の湯豆腐": {"hours": "火・水・木・金・土・日\n11:00 - 22:00"}}, {"架空の湯豆腐": ["12:00", "19:00"]})
        found = run(trip([{"slot": "lunch", "status": "wanted", "shop_name": "架空の湯豆腐"}], days=2), fake)
        self.assertEqual([("moved", "2030-03-04/lunch", "closed")], [(c["code"], c["from"], c["reason"]) for c in found["changes"]])
        self.assertTrue(any(m["name"] == "架空の湯豆腐" and m["source"] == "wish" for m in meals(found).values()))

    def test_a_wished_sweet_gets_a_snack_and_a_dish_takes_a_meal_near_its_place(self):
        fake = Fake({"祇園": [shop(f"架空食堂{n}") for n in "一二三"], "嵐山": [shop("架空豆腐", "tofu", ARASHIYAMA)]})
        found = run(trip(wishlist=[{"cuisine": "抹茶甜點"}, {"cuisine": "湯豆腐", "area_hint": "嵐山", "priority": "must"}]), fake)
        asked = {(r.area, r.genre, r.date is None) for r in fake.requests}
        self.assertIn(("祇園", "matcha", True), asked)
        self.assertIn(("嵐山", "tofu", False), asked)
        self.assertEqual("wish", next(m for m in meals(found).values() if m["name"] == "架空豆腐")["source"])

    def test_a_wished_cuisine_takes_the_day_the_user_is_there_and_else_a_dinner(self):
        fake = Fake({"祇園": [shop(f"架空食堂{n}") for n in "一二三四五"], "嵐山": [shop("架空豆腐", "tofu", ARASHIYAMA)]})
        draft = trip(days=2, wishlist=[{"cuisine": "湯豆腐", "area_hint": "嵐山"}, {"cuisine": "壽司"}])
        draft["days"].append({"date": "2030-03-05", "anchors": [{"type": "sight", "name": "架空竹林", "area": "嵐山"}]})
        run(draft, fake)
        self.assertEqual({("tofu", "2030-03-05", "lunch"), ("sushi", "2030-03-04", "dinner")},
                         {(r.genre, r.date, r.meal) for r in fake.requests if r.genre})

    def test_an_empty_calendar_says_nothing_about_a_shop_that_may_not_sell_online(self):
        fake = Fake({"祇園": [shop("架空食堂", available_times=[])]}, pages={"架空食堂": {"online_booking": None}})
        found = run(trip(), fake)
        self.assertNotIn("no_seat_listed", codes(found))
        self.assertEqual({"not_checked"}, {m["seat"] for m in meals(found).values()})

    def test_a_cake_shop_is_not_dinner(self):
        fake = Fake({"祇園": [shop("架空の菓子", "dessert"), shop("架空食堂一"), shop("架空食堂二")]})
        self.assertNotIn("架空の菓子", {m["name"] for m in meals(run(trip(), fake)).values()})

    def test_a_shop_over_the_budget_says_by_how_much(self):
        found = run(trip(budget_per_meal_jpy=3000), Fake({"祇園": [shop("架空食堂", budget_dinner="JPY 5,000 - JPY 5,999", available_times=["19:00"]),
                                                                   shop("架空食堂二", available_times=["12:00"])]}))
        self.assertEqual(2000, meals(found)["2030-03-04/dinner"]["over_budget_jpy"])

    def test_an_allergy_removes_a_shop_and_a_dislike_only_warns_about_a_fixed_one(self):
        crab = {"courses": [{"name": "蟹コース", "description": "蟹づくし"}], "cuisine": "蟹"}
        fake = Fake({"祇園": [shop("架空の蟹屋", area_genre="祇園 / 蟹"), shop("架空食堂一"), shop("架空食堂二")]},
                    {"架空の蟹屋": [shop("架空の蟹屋", area_genre="祇園 / 蟹")]}, {"架空の蟹屋": crab})
        found = run(trip(preferences={"avoid": ["蟹"]}), fake)
        self.assertNotIn("架空の蟹屋", {m["name"] for m in meals(found).values()})
        kept = run(trip([{"slot": "dinner", "status": "fixed", "shop_name": "架空の蟹屋"}], preferences={"avoid": ["蟹"]}), fake)
        self.assertEqual("架空の蟹屋", meals(kept)["2030-03-04/dinner"]["name"])
        self.assertIn("diet_risk", codes(kept))

    def test_an_unreadable_dietary_memory_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            memory = Path(directory, "memory.json")
            memory.write_text("not json")
            found = pipeline.plan(trip(), Fake({"祇園": [shop("架空食堂一"), shop("架空食堂二")]}), memory=str(memory), today=TODAY)
        self.assertIn("error", found["saved_needs"][0])

    def test_one_failed_search_leaves_the_rest_of_the_trip(self):
        fake = Fake({"祇園": [shop("架空食堂一"), shop("架空食堂二")], "嵐山": OSError("down")})
        found = run(trip([{"slot": "lunch", "status": "open", "area_hint": "嵐山"}]), fake)
        self.assertEqual(["2030-03-04/dinner"], list(meals(found)))
        self.assertEqual("search_failed", next(c for c in found["conflicts"] if c["code"] == "meal_empty")["reason"])
        self.assertEqual("partial", found["status"])

    def test_nothing_read_at_all_is_an_error_not_an_empty_plan(self):
        with self.assertRaises(OSError):
            run(trip(), Fake({"祇園": OSError("limited")}))

    def test_a_slow_answer_is_left_out_at_the_deadline(self):
        class Slow(Fake):
            def recommend(self, request):
                if request.area == "嵐山":
                    time.sleep(2)
                return super().recommend(request)
        fake = Slow({"祇園": [shop("架空食堂一"), shop("架空食堂二")]})
        with mock.patch.object(pipeline, "SEARCH_S", .3):
            started = time.monotonic()
            found = run(trip([{"slot": "lunch", "status": "open", "area_hint": "嵐山"}]), fake)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual("search_late", next(c for c in found["conflicts"] if c["code"] == "meal_empty")["reason"])

    def test_no_seat_listed_is_kept_with_its_backup(self):
        full = [shop("架空の人気店", available_times=[])]
        found = run(trip([{"slot": "lunch", "status": "open"}, {"slot": "dinner", "status": "open"}]), Fake({"祇園": full}))
        self.assertIn("no_seat_listed", codes(found))
        self.assertIn("meal_empty", codes(found))

    def test_no_seats_says_why_when_the_platform_knows(self):
        for why, seat in (("sold_out", "sold_out"), ("not_open_yet", "not_open_yet"), ("no_booking_day", "no_booking_day"),
                          *((why, why) for why in ("no_seats_around", "shop_not_listed", "online_booking_closed", "party_size_not_sold")),
                          (None, "none_listed"), (OSError("down"), "none_listed")):
            with self.subTest(why):
                full = Fake({"祇園": [shop("架空の人気店", available_times=[])]}, why=why)
                found = run(trip([{"slot": "dinner", "status": "open"}]), full)
                conflict = next(c for c in found["conflicts"] if c["code"] == "no_seat_listed")
                self.assertEqual((seat, seat), (conflict["seat"], meals(found)[conflict["meal"]]["seat"]))

    def test_only_scheduled_shops_without_seats_are_asked_why(self):
        fake = Fake({"祇園": [shop("架空食堂一"), shop("架空食堂二"), shop("架空食堂三", available_times=[])]}, why="sold_out")
        run(trip([{"slot": "lunch", "status": "open"}, {"slot": "dinner", "status": "open"}]), fake)
        self.assertEqual([], fake.asked)

    def test_a_shop_that_lists_no_times_is_asked_about_its_own_time(self):
        class DaysOnly(Fake):
            def slots(self, row, day, people): raise ValueError("no times")
        wish = [{"shop_name": "架空の名店", "priority": "must"}]
        for why, seat, told in (("open", "open", False), (None, "not_checked", False), ("sold_out", "sold_out", True), ("not_open_yet", "not_open_yet", True),
                                ("online_booking_closed", "online_booking_closed", True)):
            with self.subTest(why):
                fake = DaysOnly({"祇園": [shop("架空食堂一"), shop("架空食堂二")]}, {"架空の名店": [shop("架空の名店", available_times=[])]}, why=why)
                found = run(trip([{"slot": "dinner", "status": "open"}], wishlist=wish), fake)
                meal = next(m for m in meals(found).values() if m["name"] == "架空の名店")
                self.assertEqual((seat, meal["time"], ["架空の名店"]), (meal["seat"], fake.asked_time, fake.asked))
                self.assertEqual([seat] if told else [], [c["seat"] for c in found["conflicts"] if c["code"] == "no_seat_listed"])

    def test_two_branches_are_offered(self):
        branches = [shop("架空軒 祇園店"), shop("架空軒 嵐山店")]
        found = run(trip([{"slot": "dinner", "status": "fixed", "shop_name": "架空軒"}]), Fake({"祇園": [shop("架空食堂")]}, {"架空軒": branches}))
        self.assertEqual(2, len(next(c for c in found["conflicts"] if c["code"] == "several_branches")["choices"]))


class SaveTests(unittest.TestCase):
    def test_plan_saves_and_show_reads_it_again(self):
        from argparse import Namespace
        with tempfile.TemporaryDirectory() as directory:
            draft, file = Path(directory, "draft.json"), Path(directory, "trip.json")
            soon = date.today().replace(year=date.today().year + 1, day=4)
            draft.write_text(json.dumps({**trip(), "dates": {"start": soon.isoformat(), "end": soon.isoformat()}, "days": []}))
            options = Namespace(itinerary_cmd="plan", draft=str(draft), file=str(file), dietary_memory="/nonexistent")
            fake = Fake({"祇園": [shop("架空食堂一"), shop("架空食堂二")]})
            made = pipeline.itinerary(options, lookups=fake, render=lambda args, found: {"plan": found})
            shown = pipeline.itinerary(Namespace(itinerary_cmd="show", file=str(file)), render=lambda args, found: {"plan": found})
            self.assertEqual(made["plan"], shown["plan"])
            with self.assertRaises(ValueError):
                pipeline.itinerary(Namespace(itinerary_cmd="show", file=str(Path(directory, "none"))), render=None)
