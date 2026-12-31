"""Seats of platforms that answer one day and party size with a plain list of times."""

from argparse import Namespace
import json
import unittest

from tabetai.application.recommendation.candidates import _availability_7d
from tabetai.application.search.availability import vacancy
from tabetai.application.search.by_name import find
from tabetai.providers import markets, registry
from tabetai.providers.adapters import catchtable, inline
from tabetai.providers.adapters.day_times import REASONS

DAY = "2099-01-14"
INLINE_URL = "https://inline.app/booking/-SampleCompany1/-SampleBranch22"
CATCH_URL = "https://www.catchtable.net/shop/sample_shop"


def asked(url, **changed):
    return Namespace(**{"url": url, "id": None, "name": None, "area": None, "date": DAY, "time": "19:00", "people": 2,
                        "locale": "tw", "days": 1, **changed})


def inline_catalog(times=None, *, fail=False, paths=None):
    def opener(request, _):
        if paths is not None:
            paths.append(request.full_url)
        if "bookable-timeslots" in request.full_url:
            if fail:
                raise OSError("connection reset")
            return json.dumps({"result": [{"date": DAY, "status": "open", "times": times or {}}]}).encode()
        return json.dumps({"name": "Sample Bistro"}).encode()
    return inline.InlineCatalog(opener=opener)


def catch_catalog(state="OK", times=()):
    def opener(request, _):
        if "timeslot-enc" in request.full_url:
            return json.dumps({"timeSlotState": state, "timeSlotList": [
                {"time": clock, "isAvailable": free} for clock, free in times]}).encode()
        return json.dumps({"shopRef": "SampleShopRef_0123456", "alias": "sample_shop", "shopName": "Sample Grill"}).encode()
    return catchtable.CatchtableCatalog(opener=opener)


class DayTimesTest(unittest.TestCase):
    def test_vacancy_confirms_a_time_for_the_party(self):
        for url, catalog in ((INLINE_URL, inline_catalog({"18:30": [2, 4], "19:00": [2]})),
                             (CATCH_URL, catch_catalog(times=[("1830", True), ("1900", True), ("2000", False)]))):
            with self.subTest(url):
                found = vacancy(asked(url), catalog=catalog)
                self.assertEqual(found["availability_status"], "available")
                self.assertEqual(found["matches"][0]["available_times"], ["18:30", "19:00"])

    def test_inline_leaves_out_times_of_another_party_size(self):
        found = vacancy(asked(INLINE_URL, people=4), catalog=inline_catalog({"18:30": [2, 4], "19:00": [2]}))
        self.assertEqual((found["available"], found["availability_reason"]), (False, "nearby_slots_only"))

    def test_a_failed_read_is_never_no_seats(self):
        paths = []
        catalog = inline_catalog(fail=True, paths=paths)
        self.assertEqual(vacancy(asked(INLINE_URL), catalog=catalog)["availability_reason"], "provider_error")
        with self.assertRaises(OSError):
            inline.booking_check(asked(INLINE_URL), catalog=catalog)
        self.assertFalse([path for path in paths if "capacities" in path])  # that list ignores the party size

    def test_booking_check_says_why_there_is_no_time(self):
        def check(*args, **kw):
            found = catchtable.booking_check(asked(CATCH_URL), catalog=catch_catalog(*args, **kw))
            return found["slot_available"], found.get("availability_status"), found.get("availability_reason")

        self.assertEqual(check(times=[("1900", True)]), (True, None, None))
        self.assertEqual(check(times=[("1700", True)]), (False, None, None))
        self.assertEqual(check(times=[("1900", False)]), (False, "unavailable", None))
        self.assertEqual(check("PERIOD_EXCEEDED"), (None, "not_open_yet", "after_the_last_day_on_sale"))
        self.assertEqual(check("ONLINE_DISABLED"), (None, "unsupported", "no_online_booking"))
        self.assertEqual(check("NOT_OPENED_YET"), (None, "not_open_yet", "after_the_last_day_on_sale"))
        self.assertEqual(check("PERSON_COUNT_OUT_OF_RANGE"), (False, "unavailable", "party_too_large"))
        self.assertEqual(check("SOMETHING_NEW"), (None, "unknown", "slots_not_listed"))

    def test_inline_names_the_state_of_the_day(self):
        def check(state=None, *, last="2099-01-10", two=(), people=5):
            def opener(request, _):
                if "bookable-timeslots" not in request.full_url:
                    return b'{"name": "Sample Bistro"}'
                whole = json.loads(request.data)["startTime"][:10] != DAY  # from today to the asked day
                rows = [{"date": last, "status": "open", "times": {}}] if whole else [{"date": DAY, "status": state, "times": {t: [2] for t in two}}] if state else []
                return json.dumps({"result": rows}).encode()
            found = inline.booking_check(asked(INLINE_URL, people=people), catalog=inline.InlineCatalog(opener=opener))
            return found["slot_available"], found["availability_status"], found.get("availability_reason"), found.get("open_until")

        self.assertEqual(check("closed"), (False, "unavailable", "closed_that_day", None))
        self.assertEqual(check("booking-off")[1:3], REASONS["no_booking_day"])
        self.assertEqual(check("open"), (False, "unavailable", None, None))
        self.assertEqual(check("open", two=["19:00"]), (False, "unavailable", "no_table_for_this_party", None))
        self.assertEqual(check(), (None, "not_open_yet", "after_the_last_day_on_sale", "2099-01-10"))
        self.assertEqual(check(last=DAY)[1], "unknown")

    def test_booking_check_of_inline_links_the_page(self):
        found = inline.booking_check(asked(INLINE_URL), catalog=inline_catalog({"19:00": [2]}))
        self.assertTrue(found["slot_available"])
        self.assertEqual(found["slots"][0]["time"], "19:00")
        self.assertTrue(found["form_url"].startswith(INLINE_URL))

    def test_a_name_without_its_branch_finds_the_shop(self):
        def opener(request, _):
            return json.dumps({"result": [{"name": name, "companyId": "-SampleCompany1", "branchId": branch, "bookingLink": INLINE_URL + branch}
                                          for name, branch in (("Smith & Sample 台北店 Taipei", "-A2345678"), ("Other Grill", "-B2345678"))]}).encode()

        found = find("Smith & Sample", "台北", {"inline": inline.InlineCatalog(opener=opener)}, market="TW")
        self.assertEqual([place["name"] for place in found["places"]], ["Smith & Sample 台北店 Taipei"])
        self.assertEqual([place["name"] for place in found["possible"]], ["Other Grill"])

    def test_a_recommendation_reads_only_the_asked_day_on_catchtable(self):
        read = []
        catalog = catch_catalog()
        catalog.availability_slots = lambda venue, day, *_: read.append(day) or ["19:00"]
        found = _availability_7d({"id": "sample_shop", "name": "Sample", "url": CATCH_URL}, asked(CATCH_URL), catalog)
        self.assertEqual((read, found[0]["times"]), ([DAY], ["19:00"]))

    def test_both_answer_without_being_named(self):
        for market, name in (("TW", "inline"), ("HK", "inline"), ("KR", "catchtable")):
            self.assertIn(name, markets.route(market, "seats").direct)
            for command in ("vacancy", "booking-check"):
                self.assertTrue(registry.resolve(name).supports(command))


if __name__ == "__main__":
    unittest.main()
