"""Meals of a trip get places by hours, travel, variety and wishes. All names here are invented."""
from itertools import product
import time
from unittest import TestCase

from tabetai.domain.itinerary import Meal, Place, Stop, _Search, options_for, route, schedule, travel

THU, FRI, SAT = "2027-01-14", "2027-01-15", "2027-01-16"
EAST, CENTRE, WEST = ({"lat": 34.995, "lng": 135.785}, {"lat": 35.004, "lng": 135.769}, {"lat": 35.015, "lng": 135.678})
ALL_DAY = "11:00 - 22:00"
FRIDAY_OFF = "[月・火・水・木・土・日] 11:00 - 22:00 定休日 金曜日"


def place(name, geo=CENTRE, hours=ALL_DAY, **more):
    return Place(key=name, name=name, geo=geo, hours=hours, **more)


def no_stops(*days):
    return {day: [] for day in days}


class ScheduleTest(TestCase):
    def test_the_near_place_wins_over_a_slightly_better_one_far_away(self):
        meal = Meal(THU, "lunch", candidates=[place("架空西", WEST, quality=.7), place("架空東", EAST, quality=.6)])
        picks, backups, _, _ = schedule([meal], {THU: [Stop("清水寺", EAST, 600), Stop("宿", EAST, 1440, event="end")]})
        self.assertEqual(picks[meal.id].place.name, "架空東")
        self.assertEqual([b.place.name for b in backups[meal.id]], ["架空西"])

    def test_a_listed_closing_day_is_never_scheduled(self):
        meal = Meal(FRI, "dinner", candidates=[place("架空休", hours=FRIDAY_OFF, quality=1)])
        picks, _, _, conflicts = schedule([meal], no_stops(FRI))
        self.assertEqual(picks, {})
        self.assertEqual(conflicts, [{"code": "meal_empty", "meal": meal.id, "reason": "closed"}])

    def test_no_meal_after_the_last_order(self):
        shop = place("架空早", hours="11:00 - 20:00 (L.O. 19:00)")
        self.assertTrue(all(o.clock <= "19:00" for o in options_for(Meal(THU, "dinner"), shop)))
        self.assertEqual(options_for(Meal(THU, "dinner", clock="19:30"), shop), [])

    def test_unknown_hours_stay_possible_but_rank_lower(self):
        known, unknown = (options_for(Meal(THU, "lunch"), place("架空", hours=h))[0] for h in (ALL_DAY, None))
        self.assertGreater(known.score, unknown.score)
        self.assertEqual(unknown.hours["status"], "unknown")

    def test_a_fixed_meal_never_moves_and_a_closed_one_is_reported(self):
        meal = Meal(FRI, "dinner", "fixed", "19:00", candidates=[place("架空定", hours=FRIDAY_OFF)])
        other = Meal(THU, "dinner", candidates=[place("架空他")])
        picks, _, _, conflicts = schedule([meal, other], no_stops(THU, FRI))
        self.assertEqual((picks[meal.id].place.name, picks[meal.id].clock), ("架空定", "19:00"))
        self.assertEqual(conflicts[0]["code"], "fixed_closed")
        self.assertEqual(conflicts[0]["other_times"], [{"date": THU, "slot": "dinner", "time": "19:00"}])

    def test_two_fixed_things_at_once_are_a_conflict_and_both_stay(self):
        lunch = Meal(THU, "lunch", "fixed", "13:30", candidates=[place("架空甲")])
        snack = Meal(THU, "snack", "fixed", "14:00", candidates=[place("架空乙")])
        picks, _, _, conflicts = schedule([lunch, snack], no_stops(THU))
        self.assertEqual(len(picks), 2)
        self.assertEqual([(c["code"], c["with"]) for c in conflicts], [("fixed_clash", "架空乙")])

    def test_a_wished_shop_moves_to_a_day_when_it_is_open_and_says_so(self):
        friday, saturday = Meal(FRI, "dinner", candidates=[place("架空一")]), Meal(SAT, "dinner", candidates=[place("架空二")])
        wish = place("架空願", hours=FRIDAY_OFF, wish="must", asked_for=friday.id)
        picks, _, changes, conflicts = schedule([friday, saturday], no_stops(FRI, SAT), [wish])
        self.assertEqual(picks[saturday.id].place.name, "架空願")
        self.assertEqual(changes, [{"code": "moved", "shop": "架空願", "from": friday.id, "to": saturday.id, "reason": "closed"}])
        self.assertEqual(conflicts, [])

    def test_a_wish_that_fits_nowhere_is_reported_with_its_reason(self):
        meal = Meal(FRI, "dinner", candidates=[place("架空一")])
        _, _, _, conflicts = schedule([meal], no_stops(FRI), [place("架空願", hours=FRIDAY_OFF, wish="must")])
        self.assertEqual([(c["code"], c["shop"], c["reason"]) for c in conflicts], [("wish_not_placed", "架空願", "closed")])

    def test_a_wish_never_takes_a_meal_with_another_asked_cuisine(self):
        meal = Meal(THU, "lunch", "wanted", kind="tofu", candidates=[place("架空豆腐", kind="tofu")])
        picks, _, _, conflicts = schedule([meal], no_stops(THU), [place("架空拉麵", kind="ramen", wish="must")])
        self.assertEqual(picks[meal.id].place.name, "架空豆腐")
        self.assertEqual(conflicts[0]["reason"], "no_meal_free")

    def test_one_place_is_used_once(self):
        same = [place("架空一", quality=1), place("架空二", quality=.1)]
        meals = [Meal(day, "dinner", candidates=same) for day in (THU, FRI)]
        picks, _, _, _ = schedule(meals, no_stops(THU, FRI))
        self.assertEqual({p.place.name for p in picks.values()}, {"架空一", "架空二"})

    def test_the_same_cuisine_is_not_served_twice_in_a_row(self):
        lunch = Meal(THU, "lunch", candidates=[place("架空麵一", kind="ramen", quality=.6)])
        dinner = Meal(THU, "dinner", candidates=[place("架空麵二", kind="ramen", quality=.6), place("架空魚", kind="sushi", quality=.5)])
        picks, _, _, _ = schedule([lunch, dinner], no_stops(THU))
        self.assertEqual(picks[dinner.id].place.name, "架空魚")

    def test_a_listed_seat_wins_and_a_missing_one_is_said_not_hidden(self):
        seated, unlisted = place("架空有"), place("架空無", quality=.6)
        meal = Meal(THU, "dinner", candidates=[unlisted, seated])
        seated.seats[meal.id] = {"state": "open", "times": ["18:30"]}
        unlisted.seats[meal.id] = {"state": "none_listed", "times": []}
        picks, backups, _, conflicts = schedule([meal], no_stops(THU))
        self.assertEqual((picks[meal.id].place.name, picks[meal.id].clock, conflicts), ("架空有", "18:30", []))
        self.assertEqual(backups[meal.id][0].place.name, "架空無")
        meal.candidates = [unlisted]
        self.assertEqual(schedule([meal], no_stops(THU))[3][0]["code"], "no_seat_listed")

    def test_no_meal_before_the_train_arrives_or_too_close_to_departure(self):
        meals = [Meal(THU, "lunch", candidates=[place("架空一")]), Meal(THU, "dinner", candidates=[place("架空二")])]
        stops = {THU: [Stop("着", CENTRE, 780, True, "arrive"), Stop("発", CENTRE, 1140, True, "depart")]}
        picks, _, _, conflicts = schedule(meals, stops)
        self.assertGreaterEqual(picks[meals[0].id].clock, "13:00")
        self.assertLessEqual(picks[meals[1].id].clock, "17:20")
        self.assertEqual(conflicts, [])

    def test_travel_is_an_estimate_and_an_unknown_position_has_none(self):
        self.assertEqual(travel(CENTRE, CENTRE)["mode"], "walk")
        self.assertEqual(travel(EAST, WEST)["mode"], "train")
        self.assertTrue(travel(EAST, WEST)["estimated"])
        self.assertIsNone(travel(EAST, None))

    def test_a_sight_without_a_time_goes_where_it_adds_least_travel(self):
        order = route([Stop("宿", CENTRE, 0, event="start"), Stop("嵐山", WEST)], [Stop("昼", EAST, 720), Stop("茶", WEST, 900)])
        self.assertEqual([s.name for s in order], ["宿", "昼", "嵐山", "茶"])


class SearchQualityTest(TestCase):
    def test_the_heuristic_finds_the_best_plan_of_small_trips(self):
        kinds = ["ramen", "sushi", "tofu"]
        for seed in range(24):
            meals = []
            for d, day in enumerate((THU, SAT)):
                for s, slot in enumerate(("lunch", "dinner")):
                    found = [place(f"架空{(seed + d + s + n) % 5}", (EAST, CENTRE, WEST)[(seed * 3 + d + n) % 3],
                                   kind=kinds[(seed + s + n) % 3], quality=((seed * 7 + d * 5 + s * 3 + n * 4) % 10) / 10)
                             for n in range(3)]
                    meals.append(Meal(day, slot, candidates=found))
            stops = {day: [Stop("宿", CENTRE, 0, event="start"), Stop("宿", CENTRE, 1440, event="end")] for day in (THU, SAT)}
            search = _Search(meals, stops, [[options_for(m, p)[0] for p in m.candidates] for m in meals])
            found = search.total(search.run())
            best = max(search.total(list(c)) for c in product(*search.options) if len({o.place.key for o in c}) == 4)
            self.assertGreaterEqual(found, best - 0.5, seed)

    def test_two_weeks_stay_quick(self):
        meals, stops = [], {}
        for d in range(14, 28):
            day = f"2027-01-{d}"
            stops[day] = [Stop("宿", CENTRE, 0, event="start"), Stop("景", EAST), Stop("宿", CENTRE, 1440, event="end")]
            for slot in ("lunch", "dinner"):
                meals.append(Meal(day, slot, candidates=[place(f"架空{d}{slot}{n}", (EAST, WEST)[n % 2], quality=n / 5) for n in range(5)]))
        started = time.monotonic()
        picks, _, _, _ = schedule(meals, stops, [place(f"願{n}", wish="must") for n in range(3)])
        self.assertEqual(len(picks), 28)
        self.assertLess(time.monotonic() - started, 5)
