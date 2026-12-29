"""Itinerary share returns paste-ready text and never copies private fields. The trip is invented."""
from argparse import Namespace
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tabetai.application.itinerary import VERSION, itinerary, plan
from tabetai.commands.arguments import parse_args
from tabetai.commands.itinerary import run_itinerary
from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.itinerary import share_itinerary
from tests.test_itinerary_plan import Fake, shop, trip

SECRETS = (
    "秘密飯店XYZ", "4人", "人數 4", "預算", "8888", "超預算", "1111",
    "saved_needs", "diet_found", "diet_risk", "蝦過敏秘密", "花生",
    "conflicts", "https://secret.example/book", "assumed", "有位", "目前沒列出空位",
    "party", "booking",
)
BOOKING = {"url": "https://secret.example/book", "provider": "tabelog", "date": "2030-03-04", "time": "19:00", "people": 4}
MEAL = {"kind": "meal", "id": "2030-03-04/dinner", "slot": "dinner", "time": "19:00", "source": "recommended",
        "name": "架空食堂", "url": "https://example.test/shop", "provider": "tabelog", "area_genre": "祇園 / 湯豆腐",
        "address": "京都市東山区1", "price_jpy": 9999, "over_budget_jpy": 1111, "seat": "open", "hours": "open",
        "diet_found": ["花生"], "geo": {"lat": 35.0037, "lng": 135.7788}, "booking": BOOKING, "backups": [],
        "travel": None}
PLAN = {
    "version": VERSION, "status": "partial", "title": "架空の旅", "dates": {"start": "2030-03-04", "end": "2030-03-04"},
    "party": 4, "budget_per_meal_jpy": 8888, "changes": [], "assumed": ["party"],
    "conflicts": [{"code": "diet_risk", "shop": "架空食堂", "found": ["花生"]}],
    "saved_needs": [{"need": "蝦過敏秘密"}], "no_position": [], "pages_not_read": [], "timings_s": {},
    "days": [{"date": "2030-03-04", "travel_minutes": 0, "empty_meals": [],
              "stops": [
                  {"kind": "base", "name": "秘密飯店XYZ", "travel": None},
                  {"kind": "anchor", "name": "清水寺", "type": "sight", "time": "15:00", "travel": None},
                  {"kind": "anchor", "name": "秘密飯店XYZ", "type": "hotel", "travel": None},
                  MEAL,
                  {"kind": "base", "name": "秘密飯店XYZ", "travel": None},
              ]}],
}


def save(directory, plan=PLAN):
    path = Path(directory, "trip.json")
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


class ShareTests(unittest.TestCase):
    def share(self, lang="zh-TW", plan=PLAN):
        with tempfile.TemporaryDirectory() as directory:
            path = save(directory, plan)
            before = set(Path(directory).iterdir())
            result = itinerary(Namespace(itinerary_cmd="share", file=str(path), lang=lang), render=share_itinerary)
            self.assertEqual(before, set(Path(directory).iterdir()))
            return result

    def test_share_text_keeps_the_allowlist_and_drops_every_secret(self):
        result = self.share()
        text = result["text"]
        blob = json.dumps(result, ensure_ascii=False)
        for word in ("架空の旅", "晚餐", "19:00", "架空食堂", "祇園 / 湯豆腐", "京都市東山区1",
                     "https://example.test/shop", "maps.google.com", "清水寺"):
            self.assertIn(word, text)
        for secret in SECRETS:
            self.assertNotIn(secret, blob)
        self.assertTrue(result["maps"])
        self.assertTrue(all(link.startswith("https://maps.google.com/?q=") for link in result["maps"]))

    def test_an_old_save_without_anchor_type_omits_every_anchor(self):
        old = json.loads(json.dumps(PLAN))
        for stop in old["days"][0]["stops"]:
            stop.pop("type", None)
        text = self.share(plan=old)["text"]
        self.assertNotIn("清水寺", text)
        self.assertNotIn("秘密飯店XYZ", text)
        self.assertIn("架空食堂", text)

    def test_every_language_shares_without_a_raw_code_or_secret(self):
        for lang in I18N:
            with self.subTest(lang):
                result = self.share(lang)
                self.assertNotRegex(result["text"], r"\{\w+\}|trip_|none_listed")
                for secret in ("秘密飯店XYZ", "https://secret.example/book", "蝦過敏秘密", "花生"):
                    self.assertNotIn(secret, result["text"])

    def test_plan_saves_the_anchor_type(self):
        draft = trip()
        draft["days"][0]["anchors"] = [{"type": "sight", "name": "祇園", "time": "10:00"},
                                       {"type": "station", "name": "嵐山", "time": "18:00"}]
        found = plan(draft, Fake({"祇園": [shop("架空食堂一"), shop("架空食堂二")]}),
                     memory="/nonexistent/tabetai.json", today=date(2030, 1, 1))
        anchors = [stop for stop in found["days"][0]["stops"] if stop["kind"] == "anchor"]
        self.assertEqual({"sight", "station"}, {stop["type"] for stop in anchors})
        self.assertTrue(all(stop["kind"] != "base" or "type" not in stop for stop in found["days"][0]["stops"]))

    def test_a_missing_file_fails_like_show_and_share_sends_no_request(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = str(Path(directory, "none.json"))
            with self.assertRaises(ValueError) as caught:
                itinerary(Namespace(itinerary_cmd="share", file=missing, lang="zh-TW"), render=share_itinerary)
            self.assertEqual("No itinerary is saved yet", str(caught.exception))
            path = save(directory)
            options = parse_args(["itinerary", "share", "--file", str(path), "--lang", "zh-TW"])
            with mock.patch("tabetai.commands.itinerary.Lookups", side_effect=AssertionError("network")):
                result = run_itinerary(options)
            self.assertIn("架空食堂", result["text"])
