"""Itinerary export reads the saved plan and writes Markdown or KML. The trip is invented."""
from argparse import Namespace
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from xml.etree import ElementTree

from tabetai.application.itinerary import VERSION, itinerary
from tabetai.commands.arguments import parse_args
from tabetai.commands.itinerary import run_itinerary
from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.itinerary import export_itinerary

BOOKING = {"url": "https://example.test/a", "provider": "tabelog", "date": "2030-03-04", "time": "19:00", "people": 2}
LUNCH = {"kind": "meal", "id": "2030-03-04/lunch", "slot": "lunch", "time": "12:00", "source": "recommended",
         "name": "架空&食堂", "url": "https://example.test/lunch?a=1&b=2", "provider": "tabelog",
         "area_genre": "祇園 / 湯豆腐", "address": "京都市東山区1", "seat": "open", "hours": "open",
         "geo": {"lat": 35.0037, "lng": 135.7788}, "booking": {**BOOKING, "time": "12:00", "url": "https://example.test/lunch?a=1&b=2"},
         "backups": [], "travel": {"km": 1.0, "minutes": 13, "mode": "walk", "estimated": True}}
DINNER = {"kind": "meal", "id": "2030-03-04/dinner", "slot": "dinner", "time": "19:00", "source": "recommended",
          "name": "架空<食堂>", "url": "https://example.test/dinner", "provider": "tabelog",
          "area_genre": "祇園 / 京料理", "address": "京都市東山区2", "seat": "none_listed", "hours": "unknown",
          "booking": BOOKING, "backups": [], "travel": {"km": 0.4, "minutes": 6, "mode": "walk", "estimated": True}}
PLAN = {
    "version": VERSION, "status": "partial", "title": "架空の旅", "dates": {"start": "2030-03-04", "end": "2030-03-04"},
    "party": 2, "budget_per_meal_jpy": 6000, "changes": [], "assumed": ["party"],
    "conflicts": [{"code": "meal_empty", "meal": "2030-03-04/snack", "reason": "none_found"}],
    "saved_needs": [], "no_position": ["架空寺"], "pages_not_read": [], "timings_s": {},
    "travel_note": "Travel times are estimates from straight-line distance, not directions.",
    "days": [{"date": "2030-03-04", "travel_minutes": 19, "empty_meals": [{"id": "2030-03-04/snack", "slot": "snack"}],
              "stops": [
                  {"kind": "base", "name": "架空宿", "travel": None},
                  {"kind": "anchor", "name": "架空寺", "time": "10:00", "travel": {"km": 0.8, "minutes": 11, "mode": "walk", "estimated": True}},
                  LUNCH, DINNER,
                  {"kind": "base", "name": "架空宿", "travel": None},
              ]}],
}


def save(directory, plan=PLAN):
    path = Path(directory, "trip.json")
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


class ExportTests(unittest.TestCase):
    def export(self, fmt, lang="zh-TW", plan=PLAN, file=None):
        with tempfile.TemporaryDirectory() as directory:
            path = file or save(directory, plan)
            out = Path(directory, f"trip.{fmt}")
            result = itinerary(Namespace(itinerary_cmd="export", file=str(path), format=fmt, out=str(out), lang=lang),
                               render=export_itinerary)
            return result, out.read_text(encoding="utf-8") if out.exists() else ""

    def test_markdown_lists_each_day_in_time_order_with_links_and_seat_status(self):
        result, text = self.export("md")
        self.assertEqual(("md", 2), (result["format"], result["meals"]))
        self.assertTrue(Path(result["file"]).is_absolute())
        self.assertIn("架空の旅", text)
        self.assertIn("架空宿", text)
        self.assertIn("架空寺", text)
        self.assertIn("[架空&食堂](https://example.test/lunch?a=1&b=2)", text)
        self.assertIn("[架空<食堂>](https://example.test/dinner)", text)
        self.assertIn("京都市東山区1", text)
        self.assertIn("maps.google.com", text)
        self.assertIn("有位", text)
        self.assertIn("目前沒列出空位", text)
        self.assertIn("還沒排進去的餐", text)
        self.assertIn("附近沒找到合適的店", text)
        self.assertLess(text.index("12:00"), text.index("19:00"))
        self.assertIn("直線距離", text)
        self.assertIn("還不是訂位", text)
        self.assertNotRegex(text, r"(?m)^  已訂")

    def test_kml_puts_one_folder_per_day_and_escapes_names_and_urls(self):
        result, text = self.export("kml")
        self.assertEqual(("kml", 1, ["架空<食堂>"]), (result["format"], result["meals"], result["missing_geo"]))
        self.assertTrue(Path(result["file"]).is_absolute())
        root = ElementTree.fromstring(text)
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        folders = root.findall(".//k:Folder", ns)
        self.assertEqual(1, len(folders))
        pins = folders[0].findall("k:Placemark", ns)
        self.assertEqual(1, len(pins))
        name = pins[0].find("k:name", ns).text
        self.assertIn("2030-03-04", name)
        self.assertIn("12:00", name)
        self.assertIn("架空&食堂", name)
        self.assertIn("https://example.test/lunch?a=1&b=2", pins[0].find("k:description", ns).text)
        self.assertIn("&amp;", text)
        self.assertNotIn("架空<食堂>", text)
        self.assertNotIn("<食堂>", text)

    def test_every_language_writes_both_formats_without_a_raw_code(self):
        for lang in I18N:
            for fmt in ("md", "kml"):
                with self.subTest(lang=lang, fmt=fmt):
                    result, text = self.export(fmt, lang=lang)
                    self.assertGreater(result["meals"], 0)
                    self.assertNotRegex(text, r"\{\w+\}|trip_|none_listed")

    def test_a_missing_file_or_wrong_version_fails_like_show(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = str(Path(directory, "none.json"))
            with self.assertRaises(ValueError) as caught:
                itinerary(Namespace(itinerary_cmd="export", file=missing, format="md", out=str(Path(directory, "x.md")), lang="zh-TW"),
                          render=export_itinerary)
            self.assertEqual("No itinerary is saved yet", str(caught.exception))
            bad = Path(directory, "old.json")
            bad.write_text(json.dumps({"version": 0, "days": []}), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                itinerary(Namespace(itinerary_cmd="show", file=str(bad)), render=lambda args, found: {})
            show = str(caught.exception)
            with self.assertRaises(ValueError) as caught:
                itinerary(Namespace(itinerary_cmd="export", file=str(bad), format="md", out=str(Path(directory, "x.md")), lang="zh-TW"),
                          render=export_itinerary)
            self.assertEqual(show, str(caught.exception))

    def test_export_sends_no_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path, out = save(directory), Path(directory, "trip.md")
            options = parse_args(["itinerary", "export", "--format", "md", "--out", str(out), "--file", str(path), "--lang", "zh-TW"])
            with mock.patch("tabetai.commands.itinerary.Lookups", side_effect=AssertionError("network")):
                result = run_itinerary(options)
            self.assertEqual(2, result["meals"])
            self.assertTrue(out.is_file())
