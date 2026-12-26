"""A confirmed seat helps a place, but does not carry a hardly known one past a good one."""
import unittest

from tabetai.application.recommendation.candidates import seat_rank


class SeatOrderTest(unittest.TestCase):
    def order(self, *places):
        return [name for name, row, seat in sorted(places, key=lambda p: seat_rank(p[1], p[2]))]

    def test_a_good_bar_without_online_seats_goes_before_a_hardly_known_one_with_a_seat(self):
        self.assertEqual(
            self.order(("unknown bar", {"rating": 3.06}, True), ("plain bar", {"rating": 3.2}, False),
                       ("famous bar", {"rating": 3.73}, False), ("good bar", {"rating": 3.4}, True)),
            ["good bar", "famous bar", "unknown bar", "plain bar"])

    def test_a_place_with_no_tabelog_rating_keeps_the_credit_for_its_seat(self):
        self.assertEqual(seat_rank({"unrated": True, "rating": None}, True), 0)
        self.assertEqual(seat_rank({"unrated": True, "rating": None}, False), 3)


if __name__ == "__main__":
    unittest.main()
