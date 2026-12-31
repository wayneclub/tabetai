"""A platform's own words decide between a free time, a full day and an answer nobody gave."""

from argparse import Namespace
import json
import unittest
from unittest.mock import patch

from tabetai.providers.adapters import chope, opentable
from tabetai.providers.clients import chope as chope_client

DAY = "2027-01-08"
OPENTABLE = "https://www.opentable.com/restaurant/profile/4528"


def opentable_check(by_clock, *, time="19:00", people=2):
    """`by_clock` holds the offsets on sale, or the reason why there are none, for the hour asked."""
    asked = []

    def opener(request, _):
        clock = json.loads(request.data)["variables"]["time"]
        asked.append(clock)
        found = by_clock.get(clock, "NoTimesExist")
        if isinstance(found, Exception):
            raise found
        offsets, reasons = ([], [found]) if isinstance(found, str) else (found, [])
        return json.dumps({"data": {"availability": [None, {"restaurantId": 4528, "availabilityDays": [
            {"noTimesReasons": reasons, "slots": [{"isAvailable": True, "timeOffsetMinutes": o} for o in offsets]}]}]}}).encode()

    with patch.object(opentable, "_gql_query", side_effect=OSError("offline")):
        found = opentable.booking_check(Namespace(url=OPENTABLE, date=DAY, time=time, people=people, locale="en"),
                                        catalog=opentable.OpenTableCatalog(opener=opener))
    return found, asked


class OpenTableDayTest(unittest.TestCase):
    def test_a_free_hour_takes_one_request(self):
        found, asked = opentable_check({"19:00": [-15, 0, 15]})
        self.assertEqual((found["slot_available"], asked), (True, ["19:00"]))

    def test_times_beside_the_hour_say_that_the_hour_is_taken(self):
        found, _ = opentable_check({"19:00": [-30, 45]})
        self.assertEqual((found["slot_available"], [s["time"] for s in found["slots"]]), (False, ["18:30", "19:45"]))

    def test_an_empty_hour_is_followed_by_the_rest_of_the_day(self):
        found, asked = opentable_check({"13:00": [-60, 0]})
        self.assertEqual((found["slot_available"], [s["time"] for s in found["slots"]]), (False, ["12:00", "13:00"]))
        self.assertEqual(sorted(asked), ["01:00", "07:00", "13:00", "19:00", "23:59"])

    def test_only_a_whole_empty_day_is_unavailable(self):
        found, _ = opentable_check({})
        self.assertEqual((found["slot_available"], found["availability_status"]), (False, "unavailable"))
        for unread in ("MetaTemporarilyUnavailable", OSError("reset")):
            found, _ = opentable_check({"13:00": unread})
            self.assertEqual((found["slot_available"], found["availability_status"]), (None, "connector_recommended"))

    def test_a_day_not_on_sale_and_a_small_party_are_named(self):
        found, asked = opentable_check({"19:00": "TooFarInAdvance"})
        self.assertEqual((found["slot_available"], found["availability_status"], asked), (None, "not_open_yet", ["19:00"]))
        found, _ = opentable_check({"19:00": "BelowMinPartySize"}, people=1)
        self.assertEqual((found["availability_status"], found["availability_reason"]), ("unavailable", "party_too_small"))

    def test_a_time_after_midnight_is_not_a_time_of_the_asked_day(self):
        found, _ = opentable_check({"23:00": [0, 90]}, time="23:00")
        self.assertEqual([s["time"] for s in found["slots"]], ["23:00"])


class ChopeCityTest(unittest.TestCase):
    def test_a_bare_booking_link_keeps_the_hours_of_its_country(self):
        for rid, city in (("momombk2610bkk", "bangkok"), ("monthaichanghht2603vn", "bangkok"), ("grandcafe2011jkt", "jakarta"),
                          ("sampleplace2011bali", "bali"), ("farmersbaravenuek0326my", "singapore"), ("alatidivinegreek1601adg", "singapore")):
            self.assertEqual(chope_client.clock_city(rid) or "singapore", city)
        sent = []

        def opener(request, _):
            sent.append(request.full_url)
            return b'{"code": 200, "data": ""}'
        chope.booking_check(Namespace(url="https://book.chope.co/booking?rid=momombk2610bkk", date=DAY, time="19:00", people=2),
                            catalog=chope.ChopeCatalog(opener=opener))
        self.assertIn("/bangkok-restaurants/", sent[0])


if __name__ == "__main__":
    unittest.main()
