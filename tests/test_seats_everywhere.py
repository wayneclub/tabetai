"""Every platform with tables answers for the day and the party, and joins one comparison and one watch abroad."""

from argparse import Namespace
from datetime import datetime
import json
import unittest
from unittest.mock import patch

from tabetai.application.integration.booking_compare import _same_abroad, compare_booking
from tabetai.application.workspace.waitlist import _compared
from tabetai.presentation.muse.sellers import _TIMES, write_sellers
from tabetai.providers import registry
from tabetai.providers.adapters import eatigo, naver, resy
from tabetai.providers.transport.cooldown import failure

DAY = "2027-01-06"
NAVER = "https://m.place.naver.com/restaurant/2000000001/home"
RESY = "https://resy.com/cities/new-york-ny/venues/sample-bistro"
EATIGO = "https://eatigo.com/en/branches/3371411033005"


def asked(url, **changed):
    return Namespace(**{"url": url, "id": None, "date": DAY, "time": "19:00", "people": 2, "locale": "tw", **changed})


def answers(*rules):
    """An opener that answers by the first part found in the address or body."""
    def opener(request, _):
        text = f"{request.full_url} {(request.data or b'').decode()}"
        found = next(answer for part, answer in rules if part in text)
        if isinstance(found, Exception):
            raise found
        return json.dumps(found).encode()
    return opener


def item(ident, least, most, kind="PERSON", sub="RESTAURANT_VISIT", **more):
    return {"bizItemId": ident, "bizItemSubType": sub, "bookingCountType": kind, "isClosedBooking": False,
            "bookingCountSettingJson": {"minBookingCount": least, "maxBookingCount": most}, **more}


def hour(clock, stock=20, taken=0, sale=True, least=0, most=0):
    return {"unitStartTime": f"{DAY} {clock}:00", "unitStock": stock, "unitBookingCount": taken, "stock": 100, "bookingCount": taken,
            "occupiedBookingCount": 0, "isBusinessDay": sale, "isSaleDay": sale, "isUnitBusinessDay": sale, "isUnitSaleDay": sale,
            "isHoliday": False, "minBookingCount": least, "maxBookingCount": most}


def naver_check(items, hours=(), business="1000001", days=(), **changed):
    opened = {day: {"isSaleDay": True, "isBusinessDay": True, "isHoliday": False} for day in days}
    rows = {"data": {"schedule": {"bizItemSchedule": {"hourly": None if hours is None else list(hours)}}}} if not isinstance(hours, Exception) else hours
    catalog = naver.NaverCatalog(opener=answers(
        ("bookingBusinessId", [{"data": {"business": {"base": {"id": "1"}, "naverBooking": {"bookingBusinessId": business}}}}]),
        ("opName=bizItems", {"data": {"bizItems": items}}), ("opName=hourlySchedule", rows),
        ("opName=dailySchedule", {"data": {"schedule": {"bizItemSchedule": {"daily": {"date": opened}}}}})))
    return naver.booking_check(asked(NAVER, **changed), catalog=catalog)


class NaverSeatsTest(unittest.TestCase):
    def setUp(self):
        clock = patch.object(naver, "datetime", wraps=datetime)
        clock.start().now.return_value = datetime(2027, 1, 1, 12)
        self.addCleanup(clock.stop)

    def test_the_people_that_still_fit_decide(self):
        hours = [hour("18:00", 20, 19), hour("19:00", 20, 18), hour("20:00", 20, 20)]
        self.assertEqual([slot["time"] for slot in naver_check([item("1", 2, 8)], hours)["slots"]], ["19:00"])
        full = naver_check([item("1", 2, 8)], [hour("19:00", 20, 20)])
        self.assertEqual((full["slot_available"], full["availability_status"]), (False, "unavailable"))

    def test_a_table_for_another_party_says_that_the_party_does_not_fit(self):
        for least, most, reason in ((4, 8, "party_too_small"), (1, 1, "party_too_large")):
            found = naver_check([item("1", least, most)], [hour("19:00")])
            self.assertEqual((found["slot_available"], found["availability_reason"]), (False, reason))

    def test_the_limits_of_the_start_time_decide_when_the_item_has_none(self):
        hall = item("1", 0, 0, None)
        hours = [hour("18:00", 4, 0, least=1, most=4), hour("19:00", 10000, 0, least=3, most=12), hour("20:00", 11, 9)]
        self.assertEqual([slot["time"] for slot in naver_check([hall], hours)["slots"]], ["18:00", "20:00"])
        self.assertEqual([slot["time"] for slot in naver_check([hall], hours, people=5)["slots"]], ["19:00"])
        self.assertEqual(naver_check([hall], hours[:1], people=5)["availability_reason"], "party_too_large")
        self.assertEqual(naver_check([hall], [hour("18:00", 4, 3, least=1, most=4)])["availability_status"], "unavailable")

    def test_a_count_of_tables_is_never_read_as_people(self):
        tables, other = item("1", 0, 0, "ARRANGEMENT"), item("2", 1, 3)
        found = naver_check([tables, other], [hour("19:00", 20, 19)])
        self.assertEqual((found["slots"], found["availability_status"]), ([], "unknown"))
        # Nothing left is nothing left, whatever it counts.
        self.assertEqual(naver_check([tables, other], [hour("19:00", 2, 2)])["availability_status"], "unavailable")

    def test_a_table_that_names_its_party_answers(self):
        heads = {"arrangementCountSetting": {"isUsingHeadCount": True, "minHeadCount": 2, "maxHeadCount": 6}}
        tables = item("1", 1, 4, "ARRANGEMENT", additionalPropertyJson=heads)
        self.assertEqual([slot["time"] for slot in naver_check([tables], [hour("19:00", 50, 2)])["slots"]], ["19:00"])
        # The party takes one table, however many people it has.
        self.assertEqual([slot["time"] for slot in naver_check([tables], [hour("19:00", 2, 1, least=1, most=1)], people=6)["slots"]], ["19:00"])
        self.assertEqual(naver_check([tables], [hour("19:00", 2, 2, least=1, most=1)])["availability_status"], "unavailable")
        self.assertEqual(naver_check([tables], [hour("19:00", 50, 2)], people=8)["availability_reason"], "party_too_large")

    def test_cakes_and_pickup_are_not_tables(self):
        cake = item("1", 1, 1, sub=None, bizItemType="STANDARD", name="케이크 예약")
        nuts = item("3", 1, 4, "ARRANGEMENT", name="땅콩(택배가능)")
        found = naver_check([cake, nuts, item("2", 1, 4, bookableSettingJson={"isPaused": True})])
        self.assertEqual((found["availability_reason"], found["reason"]), ("no_online_booking", "no_online_booking"))
        self.assertEqual(naver_check([], business=None)["reason"], "no_online_booking")

    def test_a_table_without_a_kind_is_known_by_its_name(self):
        hall = item("1", 0, 0, None, sub=None, bizItemType="STANDARD", name="홀 일반 예약")
        found = naver_check([hall], [hour("19:00")])
        self.assertEqual([slot["time"] for slot in found["slots"]], ["19:00"])

    def test_a_day_that_the_restaurant_did_not_open_is_not_full(self):
        for hours in (None, [hour("19:00", 8, sale=False)]):
            off = naver_check([item("1", 1, 8)], hours, days=["2027-01-02", "2027-12-30"])
            self.assertEqual((off["slot_available"], off["availability_reason"], "open_until" in off), (False, "no_booking_day", False))
            early = naver_check([item("1", 1, 8)], hours, days=["2027-01-02"])
            self.assertEqual((early["slot_available"], early["availability_status"], early["open_until"]), (None, "not_open_yet", "2027-01-02"))

    def test_an_item_without_hours_that_day_does_not_hide_the_others(self):
        self.assertEqual(naver_check([item("1", 1, 8)], None)["availability_status"], "unknown")

    def test_a_day_that_is_not_on_sale_is_not_full(self):
        self.assertEqual(naver_check([item("1", 1, 8)], [hour("19:00", sale=False)])["availability_status"], "unknown")

    def test_a_failed_read_raises(self):
        with self.assertRaises(OSError):
            naver_check([item("1", 1, 8)], OSError("reset"))

    def test_one_kind_of_table_that_naver_cannot_answer_for_leaves_the_others(self):
        def schedule(business, ident, day, **_):
            if ident in broken:
                raise ValueError("Internal Server Error")
            return [{"time": "19:00", "on_sale": True, "left": left, "least": None, "most": None}]

        items, broken, left = [item("1", 1, 8), item("2", 1, 8)], {"1"}, 5
        with patch.object(naver.naver_booking, "day_schedule", side_effect=schedule):
            self.assertEqual([slot["time"] for slot in naver_check(items)["slots"]], ["19:00"])
            left = 0
            self.assertEqual(naver_check(items)["availability_status"], "unknown")  # the unread kind may have a table
            broken = {"1", "2"}
            with self.assertRaises(ValueError):
                naver_check(items)
            # A kind of table that takes only four to ten people answers for two without its times.
            large = [item("1", 4, 10)]
            self.assertEqual(naver_check(large)["availability_reason"], "party_too_small")
            self.assertEqual(naver_check(large, people=12)["availability_reason"], "party_too_large")
            with self.assertRaises(ValueError):
                naver_check(large, people=6)

    def test_a_time_that_has_passed_in_korea_is_not_offered(self):
        naver.datetime.now.return_value = datetime(2027, 1, 6, 18, 30)
        found = naver_check([item("1", 1, 8)], [hour("18:00"), hour("19:00")])
        self.assertEqual([slot["time"] for slot in found["slots"]], ["19:00"])


class ResyAndEatigoSeatsTest(unittest.TestCase):
    def resy(self, slots=(), state="available", last="2027-02-01", **changed):
        catalog = resy.ResyCatalog(api_key="k", opener=answers(
            ("/4/find", {"results": {"venues": [{"slots": [{"date": {"start": f"{DAY} {clock}:00"}} for clock in slots]}]}}),
            ("calendar", {"last_calendar_day": last, "scheduled": [{"date": DAY, "inventory": {"reservation": state}}]}),
            ("/3/venue", {"id": {"resy": 7}, "name": "Sample Bistro", "url_slug": "sample-bistro", "location": {"url_slug": "new-york-ny"}})))
        found = resy.booking_check(asked(RESY, **changed), catalog=catalog)
        return found["slot_available"], found.get("availability_status"), found.get("availability_reason")

    def test_resy_says_why_a_day_has_no_time(self):
        self.assertEqual(self.resy(("19:00",)), (True, None, None))
        self.assertEqual(self.resy(("17:00",)), (False, None, None))
        self.assertEqual(self.resy(state="sold-out"), (False, "unavailable", None))
        self.assertEqual(self.resy(state="closed"), (False, "unavailable", "closed_that_day"))
        self.assertEqual(self.resy(last="2027-01-02"), (None, "not_open_yet", "after_the_last_day_on_sale"))
        self.assertEqual(self.resy(), (None, "unknown", "slots_not_listed"))

    def eatigo(self, data, **changed):
        catalog = eatigo.EatigoCatalog(opener=answers(("arrivaltimes", {"code": 0, "data": data}), ("/restaurant/", {"code": 0, "data": {"pid": "9"}})))
        found = eatigo.booking_check(asked(EATIGO, **changed), catalog=catalog)
        return [slot["time"] for slot in found["slots"]], found.get("availability_status")

    def test_a_table_for_two_says_that_only_this_party_finds_none(self):
        def calendar(request, _):
            if "/3/venue" in request.full_url:
                return json.dumps({"id": {"resy": 7}, "name": "Sample", "url_slug": "sample-bistro", "location": {"url_slug": "new-york-ny"}}).encode()
            if "calendar" not in request.full_url:
                return json.dumps({"results": {"venues": [{"slots": []}]}}).encode()
            state = "available" if "num_seats=2" in request.full_url else "sold-out"
            return json.dumps({"last_calendar_day": "2027-02-01", "scheduled": [{"date": DAY, "inventory": {"reservation": state}}]}).encode()
        found = resy.booking_check(asked(RESY, people=9), catalog=resy.ResyCatalog(api_key="k", opener=calendar))
        self.assertEqual((found["slot_available"], found["availability_reason"]), (False, "no_table_for_this_party"))

    def test_eatigo_reads_the_day_and_the_party(self):
        data = {"end_day": "2027-01-29 00:00", "slots": [{"slot": f"{DAY} 19:00", "discount": 50}, {"slot": "2027-01-07 12:00", "discount": 10}]}
        self.assertEqual(self.eatigo(data), (["19:00"], None))
        self.assertEqual(self.eatigo(data, date="2027-01-08"), ([], "unavailable"))
        self.assertEqual(self.eatigo(data, date="2027-03-01"), ([], "not_open_yet"))
        self.assertEqual(self.eatigo(None, people=20), ([], "unknown"))  # nobody finds a table, so the party is not the reason


HERE = {"lat": 22.2951, "lng": 114.1726}


class Pages:
    """A platform with one page, or a map that knows the place."""

    def __init__(self, rows, details=None):
        self.rows, self.details, self.asked = rows, details or {}, []

    def restaurant_id(self, url):
        return url.rsplit("/", 1)[-1] if any(url == row["url"] for row in self.rows) else None

    def search(self, query):
        self.asked.append(query.keyword)
        return [dict(row) for row in self.rows]

    def detail(self, url, locale="tw"):
        return {**next(row for row in self.rows if row["url"] == url), **self.details.get(url, {})}


class Known(Pages):
    search = None  # it is asked by a known page only


class Broken(Pages):
    def search(self, query):
        raise OSError("reset")


def row(name, url, **facts):
    return {"name": name, "url": url, "id": "other-number", "geo": HERE, "telephone": None, "address": None, **facts}


def seats(*times):
    return lambda args: {"provider": args.provider, "id": args.url.rsplit("/", 1)[-1], "date": args.date, "time": args.time,
                         "people": args.people, "slots": [{"time": t} for t in times], "slot_available": args.time in times,
                         "times_status": "shown", "form_url": args.url, **({} if times else {"availability_status": "unavailable"})}


def compared(providers, primary, witnesses=None, **changed):
    return compare_booking(Namespace(**{"url": None, "name": None, "area": "Hong Kong", "market": "HK", "date": DAY, "time": "19:00",
                                        "people": 2, "locale": "tw", "card": None, **changed}), providers=providers, primary=primary, witnesses=witnesses)


MAP_URL, INLINE, OPEN = "https://maps.example/1", "https://inline.example/a", "https://open.example/3483"


class CompareAbroadTest(unittest.TestCase):
    def providers(self, *extra, check=seats("18:30", "19:00")):
        return {"google_maps": (Pages([row("Sample The Steakhouse", MAP_URL, telephone="+852 2000 2343", id="ChIJ1", address="20 Nathan Rd, Tsim Sha Tsui")]), None),
                "inline": (Pages([row("Sample The Steakhouse 尖沙咀", INLINE, google_place_id="ChIJ1", geo=None)]), check),
                "opentable": (Pages([row("Sample The Steakhouse - Hong Kong", OPEN, address="4th Level, 20 Nathan Road")]), check), **dict(extra)}

    def test_a_map_names_the_place_and_the_platforms_show_seats(self):
        found = compared(self.providers(), "google_maps", url=MAP_URL)
        self.assertEqual([choice["provider"] for choice in found["choices"]], ["inline", "opentable"])
        self.assertEqual(found["providers"]["google_maps"]["status"], "identity_only")
        self.assertNotIn("google_maps", [offer["provider"] for offer in found["venue"]["offers"]])
        self.assertTrue(found["identity"]["confirmed"])

    def test_a_name_with_two_branches_lists_them(self):
        providers = self.providers()
        providers["google_maps"][0].rows.append(row("Sample The Steakhouse East", MAP_URL + "2", address="1 East Rd"))
        providers["google_maps"][0].rows[0]["name"] += " West"
        with self.assertRaises(ValueError) as caught:
            compared(providers, "google_maps", name="Sample The Steakhouse")
        self.assertEqual([place["url"] for place in failure(caught.exception)["places"]], [MAP_URL, MAP_URL + "2"])

    def test_one_branch_with_exactly_the_name_is_taken(self):
        providers = self.providers()
        providers["google_maps"][0].rows[:0] = [row("Sample The Steakhouse East", MAP_URL + "2"), row("Restaurant Sample The Steakhouse", MAP_URL + "3")]
        providers["google_maps"][0].rows.pop()
        found = compared(providers, "google_maps", name="Sample The Steakhouse")
        self.assertEqual(found["providers"]["google_maps"]["url"], MAP_URL + "3")

    def test_a_list_in_the_local_script_is_proven_by_its_page(self):
        thai = Pages([row("แซมเปิล", MAP_URL)], {MAP_URL: {"name": "Sample The Steakhouse"}})
        found = compared({**self.providers(), "google_maps": (thai, None)}, "google_maps", name="Sample The Steakhouse")
        self.assertIn("opentable", found["available_providers"])

    def test_another_restaurant_there_is_not_asked(self):
        other = (Pages([row("Different Grill", OPEN)]), lambda args: self.fail("asked another restaurant"))
        found = compared(self.providers(("opentable", other)), "google_maps", url=MAP_URL)
        self.assertEqual(found["providers"]["opentable"]["status"], "not_found")

    def test_a_platform_without_a_search_is_asked_only_by_a_known_page(self):
        page = "https://seven.example/sample"
        seven = ("sevenrooms", (Known([row("Sample The Steakhouse", page, id="sample")]), seats("19:00")))
        self.assertNotIn("sevenrooms", compared(self.providers(seven), "google_maps", url=MAP_URL)["providers"])
        providers = self.providers(seven)
        providers["google_maps"][0].rows[0]["official_url"] = page
        self.assertIn("sevenrooms", compared(providers, "google_maps", url=MAP_URL)["available_providers"])

    def test_one_spot_with_the_same_name_is_one_place_unless_the_phones_differ(self):
        a, b = row("Sample The Steakhouse", "a", telephone="+852 2000 2343"), row("Sample The Steakhouse - Hong Kong", "b")
        self.assertTrue(_same_abroad(a, b))
        self.assertFalse(_same_abroad(a, {**b, "telephone": "+852 2999 9999"}))
        self.assertFalse(_same_abroad(a, {**b, "geo": {"lat": 22.3051, "lng": 114.1726}}))
        self.assertFalse(_same_abroad({**a, "name": "Sample"}, {**b, "name": "Sample Sushi Counter"}))

    def test_names_written_in_two_ways_are_one_place_at_one_door(self):
        phone = "+852 2000 2343"
        for a, b in (("Roberto's Dubai", "Robertos Dubai"), ("Sample Zeen Restaurant", "Sample Zeen @ Grand Hotel"), ("Basil", "Basil at Grand Hotel"), ("Basil Grand Hotel", "Basil @ Grand Hotel Kowloon"),
                     ("Sample Sutra Restaurant and Cafe", "Sample Sutra - Restaurant & Cafe"), ("Sample Café", "Sample Cafe")):
            with self.subTest(b):
                self.assertTrue(_same_abroad(row(a, "a", telephone=phone), row(b, "b", telephone="9000 0001" if a == "Basil" else None)))
                far = {"lat": 22.3051, "lng": 114.1726}
                self.assertFalse(_same_abroad(row(a, "a", telephone=phone), row(b, "b", geo=far)))

    def test_a_pin_in_the_middle_of_the_district_needs_the_phone(self):
        a, b = row("Sample Grill", "a", telephone="+852 2000 2343"), row("Sample Grill", "b", telephone="2000 2343", geo={"lat": 22.3031, "lng": 114.1726})
        self.assertTrue(_same_abroad(a, b))
        self.assertFalse(_same_abroad(a, {**b, "telephone": "2999 9999"}))
        self.assertFalse(_same_abroad(a, {**b, "name": "Other Grill"}))

    def test_two_pins_on_one_large_plot(self):
        pin = {"lat": 22.2958, "lng": 114.1726}  # 78 m away
        a = row("Basil Grand Hotel", "a", address="Grand Hotel, 21/100 S Sample Rd", telephone="+852 2000 2343")
        b = row("Basil @ Grand Hotel Kowloon", "b", address="21/100 South Sample Road", geo=pin)
        self.assertTrue(_same_abroad(a, b))
        self.assertFalse(_same_abroad(a, {**b, "address": "21/10 South Sample Road"}))
        self.assertFalse(_same_abroad(a, {**b, "name": "Vertigo @ Grand Hotel Kowloon"}))

    def test_a_restaurant_is_not_its_own_bar(self):
        door = {"address": "8 Finance Street, Central"}
        there = row("Grand Hotel - Caprice", "a", **door)
        self.assertFalse(_same_abroad(there, row("Grand Hotel - Caprice Bar", "b", **door)))
        self.assertTrue(_same_abroad(there, row("Caprice", "c", **door)))
        providers = self.providers(("opentable", (Pages([row("Caprice Bar", OPEN + "1", **door), row("Caprice", OPEN, **door)]), seats("19:00"))))
        providers["google_maps"][0].rows[0].update(name="Caprice", **door)
        self.assertEqual(compared(providers, "google_maps", url=MAP_URL)["providers"]["opentable"]["url"], OPEN)

    def test_the_map_may_write_the_name_in_another_way(self):
        for theirs, asked_name in (("Sample Chop House Steakhouse Downtown NYC", "Sample Chop House - Downtown"),
                                   ("樣本屋 Bite2Eat 微風南山店", "樣本屋 義式手工披薩 微風南山店")):
            providers = self.providers()
            providers["google_maps"][0].rows[0]["name"] = theirs
            found = compared(providers, "google_maps", name=asked_name)
            self.assertEqual(found["providers"]["google_maps"]["status"], "identity_only", asked_name)
        for theirs in ("Sushi Tanaka Ginza", "Sample Noodles"):
            providers = {"google_maps": (Pages([row(theirs, MAP_URL)]), None), "opentable": (Pages([]), seats("19:00"))}
            with self.assertRaisesRegex(ValueError, "not found"):
                compared(providers, "google_maps", name="Sushi Yamada Ginza")

    def test_a_name_that_the_map_does_not_know_is_asked_on_the_platforms(self):
        providers = self.providers()
        providers["google_maps"] = (Pages([row("Different Grill", MAP_URL)]), None)
        providers["opentable"][0].rows[0]["name"] = "Sample The Steakhouse"
        found = compared(providers, "google_maps", name="Sample The Steakhouse")
        self.assertIn("opentable", found["available_providers"])
        first = {"google_maps": providers["google_maps"], "sevenrooms": (Known([]), seats("19:00")), "opentable": providers["opentable"]}
        self.assertIn("opentable", compared(first, "google_maps", name="Sample The Steakhouse")["available_providers"])  # one has no search

    def unknown_to_the_map(self, rows, *platforms, name="Sample Grill"):
        """The answer when the map's own rows are not the typed name."""
        providers = {"google_maps": (Pages(rows), None), **{pname: (Pages(found), seats("19:00")) for pname, found in platforms}}
        return compared(providers, "google_maps", name=name)

    def test_two_platforms_with_one_place_confirm_each_other(self):
        phone = {"telephone": "+852 2000 2343", "address": "20 Nathan Road"}
        both = self.unknown_to_the_map([], ("opentable", [row("Sample Grill", OPEN, **phone)]), ("inline", [row("Sample Grill @ Grand Hotel", INLINE, **phone)]))
        self.assertEqual((both["identity"]["confirmed"], sorted(both["identity"]["agreed"])), (True, ["inline", "opentable"]))
        self.assertEqual(sorted(both["available_providers"]), ["inline", "opentable"])
        alone = self.unknown_to_the_map([], ("opentable", [row("Sample Grill", OPEN, **phone)]), ("inline", []))
        self.assertTrue(alone["identity"]["confirmed"])  # exactly this name, and nobody knows another place of it

    def test_one_source_is_enough_only_for_the_exact_name_and_when_everyone_answered(self):
        def confirmed(theirs, name="Sample Grill", other=None, on_map=()):
            providers = {"google_maps": (Pages([row(one, MAP_URL) for one in on_map]), None), "opentable": (Pages([row(theirs, OPEN)]), seats("19:00")),
                         "inline": (other or Pages([]), seats("19:00"))}
            return compared(providers, "google_maps", name=name)["identity"]["confirmed"]
        self.assertTrue(confirmed("Sample Grill"))
        self.assertFalse(confirmed("Sample Grill Central"))
        self.assertTrue(confirmed("Neolokal", name="Neolokal", on_map=["Other Bistro"]))
        for case in ({"name": "Espresso", "on_map": ["Pasta & Coffee Espresso Corner", "Late Room"]},  # a common word
                     {"name": "Sample Tea Bangkok"}):  # the user meant another city
            with self.assertRaises(ValueError):
                confirmed("Sample Tea", **case)
        self.assertFalse(confirmed("Sample Grill", other=Broken([])))

    def test_a_catalog_without_tables_proves_a_place_or_shows_its_namesake(self):
        far = {"lat": 22.3351, "lng": 114.1726}
        def identity(theirs, name="Sample Grill Central", listed="Sample Grill Central", **facts):
            providers = {"google_maps": (Pages([]), None), "opentable": (Pages([row(listed, OPEN, address="20 Nathan Road")]), seats("19:00")),
                         "inline": (Broken([]), seats("19:00"))}
            known = Pages([row(theirs, "https://review.example/1", **facts)] if isinstance(theirs, str) else [])
            return compared(providers, "google_maps", lambda: {"review": known if theirs != 0 else Broken([])}, name=name)["identity"]
        self.assertTrue(identity(None)["confirmed"])  # the map, a platform and a witness answered, and none has a second place
        self.assertFalse(identity(None, name="Sample Grill")["confirmed"])  # nothing explains "Central"
        self.assertTrue(identity(None, name="Sample Grill", listed="Sample Grill Nathan")["confirmed"])  # its own street
        self.assertFalse(identity(0)["confirmed"])  # a witness that fails neither proves nor breaks the answer
        proven = identity("Sample Grill Central")
        self.assertEqual((proven["confirmed"], proven["agreed"]), (True, ["opentable", "review"]))
        self.assertTrue(identity("Sample Grill Central", name="Sample Grill")["confirmed"])  # a name that is only close
        self.assertTrue(identity("샘플 그릴")["confirmed"])  # its first answer to this name, on this very spot
        self.assertFalse(identity("Other Bistro", name="Sample Grill")["confirmed"])
        twin = identity("Sample Grill", name="Sample Grill", listed="Sample Grill", geo=far, address="9 West Rd")
        self.assertEqual((twin["confirmed"], [place["address"] for place in twin["places"]]), (False, ["20 Nathan Road", "9 West Rd"]))

    def test_a_map_that_gives_one_of_two_places_with_a_short_name(self):
        def identity(name, geo, witness="openstreetmap"):
            providers = {"google_maps": (Pages([row(name, MAP_URL, address="1 East Rd")]), None), "opentable": (Pages([]), seats("19:00"))}
            return compared(providers, "google_maps", lambda: {witness: Pages([row(name, "https://map.example/2", address="9 West Rd", geo=geo)])}, name=name)["identity"]
        near, abroad = {"lat": 22.3351, "lng": 114.1726}, {"lat": 25.0, "lng": 121.5}
        twin = identity("Saffron", near)
        self.assertEqual((twin["confirmed"], [place["address"] for place in twin["places"]]), (False, ["1 East Rd", "9 West Rd"]))
        self.assertTrue(identity("Saffron", abroad)["confirmed"])
        self.assertTrue(identity("Saffron", None)["confirmed"])
        self.assertTrue(identity("Saffron", near, "review")["confirmed"])  # only the one that costs a single request is asked
        self.assertTrue(identity("Sample Saffron Garden", near)["confirmed"])

    def test_a_place_that_the_map_knows_needs_no_witness(self):
        found = compared(self.providers(), "google_maps", lambda: self.fail("asked a witness"), url=MAP_URL)
        self.assertTrue(found["identity"]["confirmed"])

    def test_two_places_of_one_name_are_for_the_user_to_choose(self):
        there = {"lat": 22.3351, "lng": 114.1726}
        with self.assertRaises(ValueError) as caught:
            self.unknown_to_the_map([], ("opentable", [row("Sample Grill Central", OPEN, address="1 East Rd")]),
                                    ("inline", [row("Sample Grill Mongkok", INLINE, address="9 West Rd", geo=there)]))
        self.assertEqual([place["address"] for place in failure(caught.exception)["places"]], ["1 East Rd", "9 West Rd"])

    def test_the_map_confirms_a_place_that_it_writes_in_another_way(self):
        phone = {"telephone": "+852 2000 2343"}
        ours = ("opentable", [row("樣本飯店 GUSTO 義大利餐廳", OPEN, address="20 Nathan Road", **phone)])
        def check(theirs, **facts):
            return self.unknown_to_the_map([row(theirs, MAP_URL, **facts)], ours, name="樣本飯店 GUSTO 義大利餐廳")["identity"]["agreed"] == ["opentable", "google_maps"]
        self.assertTrue(check("Gusto Italian Restaurant", **phone))
        self.assertFalse(check("Gusto Italian Restaurant", telephone="+852 2999 9999"))
        self.assertFalse(check("Other Italian Restaurant", **phone))  # the hotel's other restaurant
        self.assertFalse(check("Gusto Italian Restaurant", geo={"lat": 22.3351, "lng": 114.1726}, **phone))

    def test_a_namesake_in_another_city_is_not_taken(self):
        class Map(Pages):
            def search(self, query):
                far = row("Sample Bistrot", MAP_URL, geo={"lat": 44.13, "lng": 12.24}, address="56 Corso, Cesena")
                return [far] if query.keyword else [row("Other", MAP_URL + "9")]
        providers = {"google_maps": (Map([row("Sample Bistrot", MAP_URL)]), None), "opentable": (Pages([row("Sample Bistrot", OPEN)]), seats("19:00"))}
        found = compared(providers, "google_maps", name="Sample Bistrot")
        self.assertEqual(found["available_providers"], ["opentable"])
        self.assertNotEqual(found["providers"]["google_maps"]["status"], "identity_only")

    def test_the_reason_for_no_time_reaches_the_comparison(self):
        check = lambda args: {**seats()(args), "availability_status": "not_open_yet", "availability_reason": "after_the_last_day_on_sale"}
        found = compared(self.providers(check=check), "google_maps", url=MAP_URL)
        self.assertIn("after_the_last_day_on_sale", json.dumps(found["providers"]["inline"]))

    def test_the_watch_reads_every_platform(self):
        entry = {"url": MAP_URL}
        full = _compared(compared(self.providers(check=seats()), "google_maps", url=MAP_URL), entry)
        self.assertEqual((full["available"], full["availability_status"]), (False, "unavailable"))
        free = _compared(compared(self.providers(), "google_maps", url=MAP_URL), entry)
        self.assertEqual((free["available"], free["booking_url"]), (True, INLINE))
        nobody = {**self.providers(), "inline": (Pages([]), None), "opentable": (Pages([]), seats("19:00"))}
        nobody["inline"] = (Pages([]), seats("19:00"))
        gone = _compared(compared(nobody, "google_maps", url=MAP_URL), entry)
        self.assertEqual((gone["available"], gone["availability_reason"]), (False, "no_booking_page_found"))

    def test_the_card_keeps_the_asked_time_in_view(self):
        import tempfile
        from pathlib import Path
        day = [f"{h}:{m}" for h in range(10, 22) for m in ("00", "30")]
        found = compared(self.providers(check=seats(*day)), "google_maps", url=MAP_URL)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "card.html"
            self.assertTrue(write_sellers(Namespace(lang="en"), found, {"inline": "inline"}, path))
            page = path.read_text(encoding="utf-8")
        page = page.split("<script>(function(){var D=")[0]
        self.assertEqual(page.count('<button type="button" class="avchip'), 2 * _TIMES)
        self.assertEqual(page.count('class="avchip sel"'), 2)


class CommandsTest(unittest.TestCase):
    def test_a_search_reads_times_that_come_with_terms(self):
        from types import SimpleNamespace
        from tabetai.application.search.discovery import preview
        from tabetai.ports.catalog import SearchQuery
        asked_for = []

        def slots(venue, day, people, locale, time):
            asked_for.append(time)
            return [{"time": "19:00", "terms": {}}]
        catalog = SimpleNamespace(times_near_hour=True, availability_slots=slots)
        query = SearchQuery(area="London", market="GB", vacancy_date=DAY, vacancy_time="19:00", people=2)
        self.assertEqual(preview(catalog, {"id": "1"}, query, 1)[0]["times"], ["19:00"])
        self.assertEqual(asked_for, ["19:00"])

    def test_the_country_of_a_page(self):
        for given, market in (({"area": "Bangkok", "url": MAP_URL}, "TH"), ({"url": NAVER}, "KR"), ({"url": EATIGO}, None),
                              ({"url": "https://tabelog.com/tokyo/A1301/A130101/13000001/"}, "JP"), ({"name": "x"}, "JP")):
            self.assertEqual(registry.seat_market(given), market, given)

    def test_every_platform_with_seats_is_compared_somewhere(self):
        from tabetai.providers.markets import route
        from tabetai.providers.profiles import PROFILES
        for profile in PROFILES:
            if profile.booking_module and "vacancy" in profile.commands:
                markets = [m for m in profile.markets or ("US",) if m not in ("CN",)]
                self.assertTrue(any(profile.name in route(m, "compare").direct for m in markets), profile.name)

    def test_a_watch_that_no_platform_can_check_is_not_saved(self):
        from tabetai.cli import _Commands
        options = Namespace(wait_cmd="add", name="x", url=None, area="上海", date=DAY, time="19:00", people=2, also="all", provider=None,
                            plan=None, note=None, file="/nonexistent/never.json", locale="tw")
        with self.assertRaises(ValueError) as caught:
            _Commands()._waitlist(options)
        self.assertEqual(caught.exception.payload["reason"], "no_seat_source")


if __name__ == "__main__":
    unittest.main()
