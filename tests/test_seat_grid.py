from argparse import Namespace
from datetime import datetime, timedelta
from threading import Event, Lock
from unittest import TestCase, mock

from tabetai.application.integration.seat_grid import SeatGrid, sizes_near, told_times
from tabetai.providers.adapters import catchtable, eatigo, inline, naver, opentable, thefork

DAY, NEXT = "2027-02-01", "2027-02-02"
ASKED = Namespace(url="https://p.example/7", people=2, date=DAY, time="19:00", locale="en")


def slots(*times):
    return {"slots": [{"time": time} for time in times]}


class Cells:
    """A catalog that answers one day and size at a time."""

    def __init__(self, answer):
        self.answer, self.asked, self.lock = answer, [], Lock()

    def availability_slots(self, venue, day, people, locale):
        with self.lock:
            self.asked.append((day, people))
        return self.answer(day, people)


def read(catalog, checked, wait=10):
    grid = SeatGrid()
    grid.follow("shop", catalog, ASKED, {}, checked)
    return grid.collect(wait)["shop"]


class SeatGridTest(TestCase):
    def test_the_asked_size_and_its_neighbours_come_first(self):
        self.assertEqual(sizes_near(2), [2, 3, 1, 4, 5, 6, 7, 8])
        self.assertEqual(sizes_near(10), [10, 11, 9, 12, 8])

    def test_no_time_is_none_only_when_the_platform_says_so(self):
        self.assertEqual(told_times({"slots": [{"time": "19:00", "discount_percent": 20}, "18:00", {"time": None}]}), {"18:00": None, "19:00": 20})
        self.assertEqual(told_times({"slots": [], "availability_status": "unavailable"}), {})
        self.assertIsNone(told_times({"slots": [], "availability_status": "unknown"}))

    def test_a_week_is_read_cell_by_cell_within_the_limits(self):
        shop = Cells(lambda day, people: ["18:00"] if people == 3 else [])
        found = read(shop, {**slots("19:00"), "booking_limits": {"min_people": 2, "max_people": 3, "last_day": "2027-02-05"}, "day_states": {"2027-02-03": "rest"}})
        self.assertEqual(sorted(found), [DAY, NEXT, "2027-02-04", "2027-02-05"])
        self.assertEqual((found[DAY], found[NEXT]), ({2: {"19:00": None}, 3: {"18:00": None}}, {2: {}, 3: {"18:00": None}}))
        self.assertNotIn((DAY, 2), shop.asked)  # the first answer had it
        self.assertEqual(shop.asked[0], (DAY, 3))
        self.assertEqual(len(shop.asked), len(set(shop.asked)))

    def test_a_refusal_ends_the_reads_and_a_slow_one_is_not_waited_for(self):
        def once(day, people):
            if (day, people) == (DAY, 3):
                raise OSError("reset")
            return ["18:00"]
        self.assertEqual(sorted(read(Cells(once), slots("19:00"))[DAY]), [1, 2, 4, 5, 6])  # one lost answer stops nothing
        held = Event()
        self.addCleanup(held.set)

        def refuse(*_):
            error = OSError("limited")
            error.code = 429
            raise error
        shop = Cells(refuse)
        self.assertEqual(read(shop, slots("19:00")), {DAY: {2: {"19:00": None}}})
        self.assertLessEqual(len(shop.asked), 4)
        self.assertEqual(read(Cells(lambda *_: held.wait() and []), slots("19:00"), 0.01), {DAY: {2: {"19:00": None}}})

    def test_a_place_without_online_booking_is_not_read_on(self):
        shop = Cells(self.fail)
        self.assertEqual(read(shop, {"availability_status": "unsupported", "availability_reason": "no_online_booking"}), {})
        self.assertEqual(read(type("Marks", (Cells,), {"lists_times": False})(self.fail), slots("19:00")), {DAY: {2: {"19:00": None}}})


class ManyDaysTest(TestCase):
    """The reads that hold many days or sizes at once."""

    def cells(self, reads):
        return {cell: list(times) for one in reads for cell, times in one().items()}

    def test_inline_names_the_sizes_of_each_time(self):
        raw = {"result": [{"date": DAY, "status": "open", "times": {"18:00": [2, 4], "19:00": [2]}}, {"date": NEXT, "status": "closed"}]}
        with mock.patch.object(inline.client, "bookable_timeslots", return_value=raw) as asked:
            found = self.cells(inline.InlineCatalog().seat_reads({"branch_id": "b1"}, [DAY, NEXT], [2, 4]))
        self.assertEqual(found, {(DAY, 2): ["18:00", "19:00"], (DAY, 4): ["18:00"], (NEXT, 2): [], (NEXT, 4): []})
        asked.assert_called_once()

    def test_thefork_asks_for_everything_in_one_request(self):
        def batch(operations, **_):
            self.assertEqual(operations[0]["query"].count("availabilityTimeSlots("), 4)
            slot = {"dateTime": f"{DAY}T19:00:00", "hasNormalStock": True, "bestOffer": {"discountPercentage": 30}}
            return {"AvailabilityTimeSlots": {"c0": [slot, {**slot, "dateTime": f"{DAY}T20:00:00", "hasNormalStock": False}], "c1": [], "c2": None}}
        catalog = thefork.TheForkCatalog()
        with mock.patch.object(catalog._client, "batch", side_effect=batch):
            [one] = catalog.seat_reads({"url": "https://www.thefork.com/restaurant/shop-r123"}, [DAY, NEXT], [2, 4])
            self.assertEqual(one(), {(DAY, 2): {"19:00": 30}, (DAY, 4): {}})  # without an answer it stays unknown

    def test_eatigo_answers_for_all_days_of_a_size(self):
        with mock.patch.object(eatigo.client, "branch_detail", return_value={"pid": 5}), \
                mock.patch.object(eatigo.client, "arrival_times", side_effect=lambda ident, pid, people, opener: {"slots": [{"slot": f"{NEXT} 18:30:00"}]} if people == 2 else None):
            found = self.cells(eatigo.EatigoCatalog().seat_reads({"url": "https://eatigo.com/en/branches/3371000000001"}, [DAY, NEXT], [2, 9]))
        self.assertEqual(found, {(DAY, 2): [], (NEXT, 2): ["18:30"], (DAY, 9): [], (NEXT, 9): []})

    def test_catchtable_asks_only_for_the_sizes_a_day_takes(self):
        catalog = catchtable.CatchtableCatalog()
        rows = {"daySlotList": [{"date": DAY, "availablePersonCounts": [2]}, {"date": NEXT, "availablePersonCounts": []}]}
        with mock.patch.object(catchtable.client, "day_slots", return_value=rows), mock.patch.object(catalog, "day_times", return_value=(["18:00"], None)) as asked:
            found = self.cells(catalog.seat_reads({"shop_ref": "x"}, [DAY, NEXT, "2027-02-03"], [2, 4]))
        self.assertEqual(found, {(DAY, 2): ["18:00"], (DAY, 4): [], (NEXT, 2): [], (NEXT, 4): []})
        asked.assert_called_once()

    def test_opentable_does_not_take_an_empty_hour_for_an_empty_day(self):
        days = [{"dayOffset": 0, "slots": [{"isAvailable": True, "timeOffsetMinutes": -30}]}, {"dayOffset": 1, "slots": [], "noTimesReasons": ["NoTimesExist"]},
                {"dayOffset": 2, "slots": [], "noTimesReasons": ["BlockedDay"]}]
        catalog = opentable.OpenTableCatalog()
        with mock.patch.object(catalog, "_availability", return_value={"data": {"availability": [{"restaurantId": 7777, "availabilityDays": days}]}}):
            found = self.cells(catalog.seat_reads({"url": "https://www.opentable.com/restaurant/profile/7777"}, [DAY, NEXT, "2027-02-03"], [2], "19:00"))
        self.assertEqual(found, {(DAY, 2): ["18:30"], ("2027-02-03", 2): []})

    def test_naver_judges_each_kind_of_table_for_all_days(self):
        first, second = ((datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d") for days in (9, 10))
        slot = {"on_sale": True, "left": 1, "least": None, "most": None}
        items = [{"id": "a", "by_table": True, "least": 1, "most": 2}, {"id": "b", "by_table": True, "least": 3, "most": 4}]
        told = {"a": {first: [{**slot, "time": "18:00"}]}, "b": {first: [{**slot, "time": "20:00"}], second: [{**slot, "time": "20:00"}]}}
        with mock.patch.object(naver.client, "booking_business", return_value="9"), mock.patch.object(naver.naver_booking, "table_items", return_value=items), \
                mock.patch.object(naver.naver_booking, "schedule", side_effect=lambda business, item, *_, **__: told[item]):
            found = self.cells(naver.NaverCatalog().seat_reads({"url": "https://pcmap.place.naver.com/restaurant/1234567/home"}, [first, second], [2, 3, 5]))
        self.assertEqual(found, {(first, 2): ["18:00"], (first, 3): ["20:00"], (first, 5): [], (second, 2): [], (second, 3): ["20:00"], (second, 5): []})
