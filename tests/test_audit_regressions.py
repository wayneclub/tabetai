"""Regressions from the 2026-12-21 pre-share audit."""
import argparse
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.signals import _ayce_info, _online_booking
from tabetai.providers.adapters.tabelog import area_path


class AuditRegressions(unittest.TestCase):
    def test_accepting_reservations_is_not_no_booking(self):
        self.assertIs(_online_booking(
            {"reservation_policy": "予約を受け付けています"}), True)
        self.assertIs(_online_booking(
            {"reservation_policy": "予約を受け付けていません"}), False)

    def test_ayce_negation(self):
        info = _ayce_info("食べ放題ではありません、飲み放題のみ")
        self.assertEqual(info, {"food": False, "drink": True})

    def test_area_aliases_and_path_validation(self):
        self.assertEqual(area_path("Tokyo"), "tokyo")
        self.assertEqual(area_path("大阪"), "osaka")
        self.assertIsNone(area_path("tokyo/../../en/rstLst"))
        self.assertEqual(area_path("tokyo/A1301/A130101"), "tokyo/A1301/A130101")


if __name__ == "__main__":
    unittest.main()
