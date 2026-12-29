"""A full meal offers a wait option that waitlist add can take as-is. The trip is invented."""
from argparse import Namespace
import json
from pathlib import Path
import tempfile
import unittest

from tabetai.application.workspace.waitlist import waitlist
from tabetai.commands.arguments import parse_args
from tabetai.presentation.muse.itinerary import render_itinerary
from tabetai.providers import registry
from tests.test_itinerary_card import BOOKING, PLAN

WAIT_SEATS = ("sold_out", "not_open_yet", "none_listed", "no_seats_around", "not_checked")
NO_WAIT = ("no_booking_day", "shop_not_listed", "online_booking_closed", "party_size_not_sold")


def full_plan(seat="none_listed", booking=BOOKING, provider="tabelog"):
    plan = json.loads(json.dumps(PLAN))
    meal = plan["days"][0]["stops"][1]
    meal["seat"] = seat
    if booking is None:
        meal.pop("booking", None)
    else:
        meal["booking"] = {**booking, "provider": provider}
        meal["provider"] = provider
    conflict = next(c for c in plan["conflicts"] if c["code"] == "no_seat_listed")
    conflict.update(seat=seat, times=[] if seat != "none_listed" else ["18:00"])
    return plan


def render(plan, lang="zh-TW", wait_providers=None):
    with tempfile.TemporaryDirectory() as directory:
        args = Namespace(lang=lang, out_dir=directory, wait_providers=wait_providers)
        return render_itinerary(args, plan)


def wait_option(result):
    options = next(c for c in result["conflicts"] if c["code"] == "no_seat_listed")["options"]
    return next((option for option in options if isinstance(option, dict) and option.get("wait")), None), options


class WaitOptionTests(unittest.TestCase):
    def test_a_full_meal_carries_waitlist_fields_from_its_booking(self):
        option, options = wait_option(render(full_plan()))
        self.assertEqual("幫我候補 架空<食堂>", option["label"])
        self.assertEqual({"name": "架空<食堂>", "url": BOOKING["url"], "date": "2030-03-04", "time": "19:00",
                          "people": 2, "provider": "tabelog"}, option["wait"])
        self.assertEqual(["18:00", "架空の控え"], [item for item in options if isinstance(item, str)])

    def test_the_wait_payload_feeds_waitlist_add(self):
        option, _ = wait_option(render(full_plan()))
        wait = option["wait"]
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory, "wait.json"))
            argv = ["waitlist", "--file", path, "add", "--name", wait["name"], "--url", wait["url"],
                    "--date", wait["date"], "--time", wait["time"], "--people", str(wait["people"])]
            if wait.get("provider"):
                argv += ["--provider", wait["provider"]]
            added = waitlist(parse_args(argv), check_availability=lambda *a, **k: None)["added"]
        self.assertEqual((wait["name"], wait["url"], wait["date"], wait["time"], wait["people"], wait["provider"]),
                         (added["name"], added["url"], added["date"], added["time"], added["people"], added["provider"]))

    def test_places_that_will_not_open_a_seat_offer_no_wait(self):
        for seat in NO_WAIT:
            with self.subTest(seat):
                option, options = wait_option(render(full_plan(seat)))
                self.assertIsNone(option)
                self.assertFalse(any(isinstance(item, dict) for item in options))

    def test_not_open_yet_still_offers_wait_and_is_not_called_full(self):
        result = render(full_plan("not_open_yet"))
        option, _ = wait_option(result)
        text = next(c for c in result["conflicts"] if c["code"] == "no_seat_listed")["text"]
        self.assertIsNotNone(option)
        self.assertIn("還沒開放訂位", text)
        self.assertIn("不是客滿", text)

    def test_an_unknown_provider_is_left_off_so_the_url_can_decide(self):
        allowed = registry.names("vacancy")
        self.assertIn("tabelog", allowed)
        option, _ = wait_option(render(full_plan(provider="tabelog"), wait_providers=allowed))
        self.assertEqual("tabelog", option["wait"]["provider"])
        option, _ = wait_option(render(full_plan(provider="unknown-site"), wait_providers=allowed))
        self.assertNotIn("provider", option["wait"])

    def test_string_options_on_other_conflicts_stay_strings(self):
        result = render(PLAN)
        for conflict in result["conflicts"]:
            if conflict["code"] == "no_seat_listed":
                continue
            for option in conflict.get("options", ()):
                self.assertIsInstance(option, str)
        self.assertEqual("換掉一餐", result["options"][-1]["label"])
