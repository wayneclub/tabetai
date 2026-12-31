"""Itinerary cards, sentences and options. The trip is invented."""
from argparse import Namespace
import json
from pathlib import Path
import re
import tempfile
import unittest

from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.itinerary import render_itinerary

BOOKING = {"url": "https://example.test/a", "provider": "tabelog", "date": "2030-03-04", "time": "19:00", "people": 2}
DINNER = {"kind": "meal", "id": "2030-03-04/dinner", "slot": "dinner", "time": "19:00", "source": "recommended", "name": "架空<食堂>",
          "url": "https://example.test/a", "provider": "tabelog", "rating": 3.5, "price_jpy": 5000, "over_budget_jpy": 1000, "seat": "open",
          "hours": "unknown", "booking": BOOKING, "backups": [{"name": "架空の控え", "url": "https://example.test/b", "time": "19:30", "seat": "open"}],
          "travel": {"km": 1.0, "minutes": 13, "mode": "walk", "estimated": True}}
MEAL = "2030-03-04/lunch"
TIMES = [{"date": "2030-03-04", "slot": "dinner", "time": "19:00"}]
CONFLICTS = [
    {"code": "fixed_closed", "meal": MEAL, "shop": "架空軒", "reason": "closed_day", "other_times": TIMES},
    {"code": "fixed_clash", "meal": MEAL, "shop": "架空軒", "with": "架空寺"},
    *({"code": "meal_empty", "meal": MEAL, "reason": reason} for reason in
      ("none_found", "closed", "no_time", "none_left", "no_area", "diet", "search_late", "search_failed")),
    {"code": "no_seat_listed", "meal": "2030-03-04/dinner", "shop": "架空<食堂>", "times": ["18:00"]},
    *({"code": "wish_not_placed", "shop": "架空軒", "priority": "nice", "reason": reason, "other_times": TIMES}
      for reason in ("no_meal_free", "closed", "others_fit_better")),
    {"code": "shop_not_found", "shop": "架空軒", "possible": [{"name": "別の店"}]},
    {"code": "shop_not_checked", "shop": "架空軒"},
    {"code": "several_branches", "shop": "架空軒", "used": "架空軒 本店", "choices": [{"name": "架空軒 本店"}, {"name": "架空軒 北店"}]},
    {"code": "diet_risk", "shop": "架空軒", "found": ["shrimp", "raw"]},
]
PLAN = {"status": "partial", "changes": [{"code": "moved", "shop": "架空軒", "from": MEAL, "to": "2030-03-04/dinner", "reason": r}
                                         for r in ("closed", "better_fit")],
        "conflicts": CONFLICTS, "assumed": ["party", "days[0].meals[0].time"], "no_position": ["架空寺"], "timings_s": {},
        "days": [{"date": "2030-03-04", "travel_minutes": 13, "empty_meals": [{"id": MEAL, "slot": "lunch"}],
                  "stops": [{"kind": "base", "name": "架空宿", "travel": None}, DINNER, {"kind": "base", "name": "架空宿", "travel": None}]}]}


class ItineraryCardTests(unittest.TestCase):
    def render(self, lang="zh-TW", plan=PLAN):
        with tempfile.TemporaryDirectory() as directory:
            result = render_itinerary(Namespace(lang=lang, out_dir=directory), plan)
            return result, [Path(card).read_text(encoding="utf-8") for card in result["cards"]]

    def test_meal_address_opens_without_script(self):
        day = dict(PLAN["days"][0], stops=[dict(DINNER, address="架空町 2F & 3F")])
        _, cards = self.render(plan=dict(PLAN, days=[day]))
        self.assertIn("架空町 2F &amp; 3F</a></details>", cards[0])
        self.assertIn("maps.google.com/?q=", cards[0])
        self.assertNotIn("<script", cards[0])

    def test_every_language_says_everything_without_a_raw_code_or_field(self):
        for lang in I18N:
            result, cards = self.render(lang)
            self.assertEqual(len(CONFLICTS), len(result["conflicts"]))
            said = [*result["brief"], *(c["text"] for c in result["conflicts"]), *(o["label"] for o in result["options"])]
            for text in [*said, re.sub(r"<style>.*?</style>", "", cards[0], flags=re.S)]:
                self.assertNotRegex(text, r"\{\w+\}|trip_|none_listed|2030-03", lang)

    def test_names_are_escaped_and_the_card_has_no_script_or_outside_file(self):
        card = self.render()[1][0]
        self.assertIn("架空&lt;食堂&gt;", card)
        self.assertNotRegex(card, r"<script|<img|@import|url\(")

    def test_the_card_shows_what_is_missing(self):
        card = self.render()[1][0]
        for text in ("還沒有合適的店", "營業時間未確認", "超預算 ¥1,000", "步行約 13 分鐘", "從 架空宿 出發", "回到 架空宿"):
            self.assertIn(text, card)

    def test_a_tapped_meal_carries_what_booking_needs(self):
        options = self.render()[0]["options"]
        self.assertEqual("訂 3/4 (一) 晚餐 架空<食堂>", options[0]["label"])
        self.assertEqual(BOOKING, options[0]["booking"])
        self.assertEqual("換掉一餐", options[-1]["label"])

    def test_a_full_place_offers_times_waiting_and_backups_and_is_not_offered_as_bookable(self):
        full = json.loads(json.dumps(PLAN))
        full["days"][0]["stops"][1]["seat"] = "none_listed"
        result = self.render(plan=full)[0]
        choices = next(c for c in result["conflicts"] if c["code"] == "no_seat_listed")["options"]
        self.assertEqual(["18:00", "架空の控え"], [item for item in choices if isinstance(item, str)])
        wait = next(item for item in choices if isinstance(item, dict))
        self.assertEqual("幫我候補 架空<食堂>", wait["label"])
        self.assertEqual(BOOKING, {key: wait["wait"][key] for key in BOOKING})
        self.assertEqual(["換掉一餐"], [o["label"] for o in result["options"]])

    def test_the_reason_for_no_seats_is_said_on_the_card_and_in_chat(self):
        for seat, pill, text, waits in (("sold_out", "線上已無空位", "線上已無空位", True), ("not_open_yet", "應該還沒開放訂位", "應該還沒開放訂位", True),
                                        ("no_booking_day", "當天不收線上訂位", "這天不收線上訂位", False),
                                        ("shop_not_listed", "訂位平台上已找不到", "不是客滿", False), ("no_seats_around", "前後幾天也沒空位", "前後幾天都沒列出空位", True), ("online_booking_closed", "不可網路訂位", "不是客滿", False),
                                        ("party_size_not_sold", "這個人數不能線上訂", "不是客滿", False)):
            with self.subTest(seat):
                plan = json.loads(json.dumps(PLAN))
                plan["days"][0]["stops"][1]["seat"] = seat
                conflict = next(c for c in plan["conflicts"] if c["code"] == "no_seat_listed")
                conflict.update(seat=seat, times=[])
                result, cards = self.render(plan=plan)
                said = next(c for c in result["conflicts"] if c["code"] == "no_seat_listed")
                self.assertIn(pill, cards[0])
                self.assertIn(text, said["text"])
                labels = [item["label"] if isinstance(item, dict) else item for item in said["options"]]
                self.assertEqual(waits, "幫我候補 架空<食堂>" in labels)
                self.assertEqual(["換掉一餐"], [o["label"] for o in result["options"]])
