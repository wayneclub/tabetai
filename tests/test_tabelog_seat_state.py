"""Why Tabelog lists no seats on a day: none left, closed to booking, or not on sale yet."""
import json
import unittest
from unittest.mock import patch

from tabetai.providers.adapters import tabelog

VENUE = {"id": "1", "url": "https://tabelog.com/tokyo/A1301/A130101/1/"}


class SeatStateTest(unittest.TestCase):
    def state(self, day, marks, seated=(), people=2):
        """`marks` are the statuses of the calendar, which ends on 2030-02-28 however far the shop sells."""
        self.asked = []

        def fetch(url, *_args, **_more):
            if "find_vacancy_date_with_status" in url:
                return json.dumps({"list": [{"year": 2030, "month": int(d[:2]), "day": int(d[3:]), "available": n} for d, n in marks.items()]})
            asked = url.split("svd=")[1][:8]
            self.asked.append(asked)
            self.assertIn("svps=2", url)
            return json.dumps({"selection": [{"time": "18:00"}] if asked in seated else []})
        with patch.object(tabelog, "fetch", fetch):
            return tabelog.TabelogCatalog().seat_state(VENUE, day, people, "tw")

    MARKS = {"02-25": 2, "02-26": 0, "02-27": 3, "02-28": 4}

    def test_a_day_on_the_calendar(self):
        self.assertEqual("sold_out", self.state("2030-02-26", self.MARKS))
        self.assertEqual("sold_out", self.state("2030-02-25", self.MARKS))  # seats, but not for this party or meal
        self.assertEqual("no_booking_day", self.state("2030-02-27", self.MARKS))
        self.assertEqual("no_booking_day", self.state("2030-02-28", self.MARKS))
        self.assertEqual([], self.asked)

    def test_the_end_of_the_calendar_is_not_the_end_of_the_sale(self):
        self.assertEqual("sold_out", self.state("2030-03-13", self.MARKS, seated={"20300315"}))

    def test_a_large_party_does_not_make_the_days_look_unsold(self):
        self.assertEqual("sold_out", self.state("2030-03-13", self.MARKS, seated={"20300315"}, people=12))

    def test_nothing_around_the_day_is_not_on_sale_yet(self):
        self.assertEqual("not_open_yet", self.state("2030-04-20", self.MARKS))

    def test_the_last_days_on_sale_stay_open(self):
        # Seats before it and none after: the sale may end here, or this day may be full.
        self.assertIsNone(self.state("2030-03-31", self.MARKS, seated={"20300330"}))

    def test_a_shop_that_sells_no_day_online_says_nothing(self):
        self.assertIsNone(self.state("2030-04-20", {}))
        self.assertIsNone(self.state("2030-04-20", {"02-26": 0, "02-27": 3}))


if __name__ == "__main__":
    unittest.main()
