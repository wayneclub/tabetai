"""Date-specific evidence never becomes permanent closure or a seat."""
from unittest import TestCase
from tabetai.domain.food_hours import restaurant_visit
from tabetai.providers.clients.google_places import _dated_hours, _week_hours
from tabetai.providers.opentable_links import restaurant_id


class VisitTest(TestCase):
    def visit(self, parts, clock="13:00", day="2027-01-01"):
        record = [None]*203 + [[[["Friday", 5, [2027, 1, 1], *parts]]]]
        dates = _dated_hours(record)
        return restaurant_visit({}, {"google": {"dated_hours": dates}}, day, clock, "JP")

    def test_warning_is_not_closure(self):
        parts = [[["Closed"]], 0, 2, ["May differ", "New Year", 2]]
        self.assertEqual(self.visit(parts)["status"], "unknown")
        parts[3][2] = 1
        self.assertEqual(self.visit(parts)["status"], "closed")
        self.assertEqual(self.visit(parts, day="2027-01-08")["status"], "unknown")
        self.assertIsNone(self.visit(parts, day=None))

    def test_a_place_that_never_closes(self):
        always = [["Open 24 hours", [[], []]]]
        self.assertEqual(_week_hours([None] * 203 + [[[["Friday", 5, [2027, 1, 1], always, 0, 1]]]]), {"some_hours": "Fri 00:00-24:00"})
        self.assertEqual(self.visit([always, 1, 1], "03:00")["status"], "open")
        late = [["17:00-00:00", [[17], []]]]  # midnight is left out
        self.assertEqual(_week_hours([None] * 203 + [[[["Friday", 5, [2027, 1, 1], late, 0, 1]]]]), {"some_hours": "Fri 17:00-00:00"})

    def test_break_and_invalid_intervals(self):
        parts = [[["noon", [[12], [14]]], ["night", [[18, 30], [22]]]], 1, 1]
        self.assertEqual(self.visit(parts)["status"], "open")
        self.assertEqual(self.visit(parts, "14:00")["status"], "closed")
        self.assertEqual(self.visit(parts, "18:30")["status"], "open")
        self.assertEqual(self.visit(parts, None)["status"], "unknown")
        parts[0][0][1][0] = [99]
        self.assertEqual(self.visit(parts)["status"], "unknown")

    def test_overnight_and_conflicting_closure(self):
        parts = [[["late", [[20], [2]]]], 1, 1]
        self.assertEqual(self.visit(parts, "01:30", "2027-01-02")["status"], "open")
        self.assertEqual(self.visit(parts, "02:00", "2027-01-02")["status"], "unknown")
        dates = {"2027-01-01": {"status": "special", "intervals": [[1200, 1560]]},
                 "2027-01-02": {"status": "closed"}}
        result = restaurant_visit({"dated_hours": dates}, {}, "2027-01-02", "01:30", "JP")
        self.assertEqual(result["status"], "unknown")

    def test_legacy_group_paths_are_scoped(self):
        self.assertEqual(restaurant_id("https://www.opentable.com/sushi-of-gari-46"), "sushi-of-gari-46")
        self.assertIsNone(restaurant_id("https://www.opentable.com/s"))
        self.assertIsNone(restaurant_id("https://example.org/sushi-of-gari-46"))
