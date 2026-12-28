"""A confirmed seat helps a place, but does not carry a hardly known one past a good one."""
import unittest

from tabetai.application.recommendation.candidates import seat_rank
from tabetai.domain.discovery_rank import reputation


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

    def test_every_platform_is_judged_on_its_own_scale(self):
        def place(provider, rating, reviews):
            return {"provider": provider, "source_rating": rating, "source_reviews": reviews, "unrated": True}
        tiny, usual, loved = place("google", 4.9, 12), place("google", 4.2, 300), place("opentable", 4.8, 800)
        reputation([tiny, usual, loved], "google", {"google": (4.2, 5.0), "opentable": (4.1, 4.9)})
        self.assertEqual([seat_rank(p, False) for p in (tiny, usual, loved)], [3, 3, 1])
        self.assertEqual(seat_rank(tiny, True), 0)


if __name__ == "__main__":
    unittest.main()
