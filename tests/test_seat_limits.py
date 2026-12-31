"""A platform's own words decide between a free time, a full day and an answer nobody gave."""

from argparse import Namespace
import json
import unittest
from unittest.mock import patch

from tabetai.application.integration import booking_compare
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import chope, grab_dineout, openrice, opentable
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

    def test_a_blocked_day_and_a_place_that_is_only_listed_are_not_full(self):
        found, _ = opentable_check({"19:00": "BlockedDay"})
        self.assertEqual((found["availability_status"], found["availability_reason"]), opentable.REASONS["no_booking_day"])
        listed = opentable.OpenTableCatalog(opener=lambda request, _: b'{"data": {"availability": [null]}}')
        found = opentable.booking_check(Namespace(url=OPENTABLE, date=DAY, time="19:00", people=2, locale="en"), catalog=listed)
        self.assertEqual((found["slot_available"], found["availability_reason"]), (None, "no_online_booking"))

    def test_a_time_after_midnight_is_not_a_time_of_the_asked_day(self):
        found, _ = opentable_check({"23:00": [0, 90]}, time="23:00")
        self.assertEqual([s["time"] for s in found["slots"]], ["23:00"])


GRAB = "https://dineout.grab.com/{}/en/restaurants/sample-place--1-C2UAFFKHSAU2AJ"


def grab_check(country, rid, *, geo=None, options=("12:00 pm", "7:00 pm"), accepts=True):
    sent = []
    schema = {"@type": "Restaurant", "name": "Sample Place", "acceptsReservations": accepts,
              **({"geo": {"latitude": geo[0], "longitude": geo[1]}} if geo else {})}
    chunk = json.dumps(json.dumps({"chope_merchant_id": rid}, separators=(",", ":")) if rid else "")
    page = f'<script type="application/ld+json">{json.dumps(schema)}</script><script>self.__next_f.push([1,{chunk}])</script>'

    def opener(request, _):
        sent.append(request.full_url)
        if "get_times" in request.full_url:
            return json.dumps({"code": 200, "data": "".join(f'<option reservation_charge="0" value="{o}">{o}</option>' for o in options)}).encode()
        return page.encode()

    found = grab_dineout.booking_check(Namespace(url=GRAB.format(country), date=DAY, time="19:00", people=2, locale="en"),
                                       catalog=grab_dineout.GrabDineOutCatalog(opener=opener))
    return found, sent


class GrabSeatsTest(unittest.TestCase):
    def test_grab_tables_are_read_from_the_chope_page_it_names(self):
        found, sent = grab_check("my", "sampleplace0326my")
        self.assertEqual((found["slot_available"], [s["time"] for s in found["slots"]]), (True, ["12:00", "19:00"]))
        self.assertEqual(found["form_url"], "https://book.chope.co/booking?rid=sampleplace0326my")
        self.assertIn("/singapore-restaurants/", sent[-1])

    def test_the_hours_are_those_of_the_restaurant(self):
        for country, geo, city in (("vn", None, "bangkok"), ("th", None, "bangkok"), ("sg", None, "singapore"),
                                   ("id", (-6.2, 106.8), "jakarta"), ("id", (-8.7, 115.2), "bali")):
            self.assertIn(f"/{city}-restaurants/", grab_check(country, "sampleplace2603", geo=geo)[1][-1])

    def test_a_place_without_online_tables_is_not_full(self):
        self.assertEqual(grab_check("my", None, accepts=False)[0]["reason"], "no_online_booking")
        self.assertEqual(grab_check("my", None)[0]["availability_status"], "unknown")
        found = grab_check("my", "sampleplace0326my", options=())[0]
        self.assertEqual((found["slot_available"], found["availability_status"]), (None, "unknown"))

    def test_a_name_is_searched_on_the_site(self):
        sent = []

        def opener(request, _):
            sent.append(request.full_url)
            if "query=" not in request.full_url:
                return b""
            first, second, cafe = ({"merchant_id": ident, "name": name, "address": {"full_address": address}, "latlng": {"latitude": 3.1617, "longitude": 101.7198}}
                                   for ident, name, address in (("1-C2UAFFKHSAU2AJ", "Hanare Japanese Restaurant - Intermark", "182 Jalan Tun Razak"),
                                                                ("1-C2UAFFKHSAU2AK", "Hanare Japanese Restaurant - Bangsar", "1 Jalan Maarof"),
                                                                ("1-C4MKVY6KTAEAT2", "Cafe Jeliro", "2 Jalan Ampang")))
            rows = [{**first, "branch_merchants": [first, second]}, cafe]
            chunk = json.dumps(json.dumps({"merchants": rows}, separators=(",", ":")))
            link = '<a data-merchant-id="1-C2UAFFKHSAU2AJ" href="/my/en/restaurants/hanare--1-C2UAFFKHSAU2AJ">'
            return f"{link}<script>self.__next_f.push([1,{chunk}])</script>".encode()
        catalog = grab_dineout.GrabDineOutCatalog(opener=opener)
        # A name on the map may carry its advertising.
        found = catalog.search(
            SearchQuery(keyword="Hanare Japanese | Intermark Mall | Omakase", market="MY", area="KLCC", limit=5))
        self.assertIn("https://dineout.grab.com/my/en?query=Hanare+Japanese", sent)
        self.assertEqual([(row["name"][29:], row["address"], row["url"].rsplit("/", 1)[1]) for row in found], [
            ("Intermark", "182 Jalan Tun Razak", "hanare--1-C2UAFFKHSAU2AJ"), ("Bangsar", "1 Jalan Maarof", "restaurant--1-C2UAFFKHSAU2AK")])
        # The comparison asks only for the name, and the address picks the branch.
        sent.clear()
        place = {"name": "Hanare Japanese Restaurant", "address": "1 Jalan Maarof", "geo": {"lat": 3.1617, "lng": 101.7198}, "market": "MY"}
        booking_compare._find_abroad(place, catalog, "KLCC", "MY", "en")
        self.assertEqual(sent, ["https://dineout.grab.com/my/en?query=Hanare+Japanese+Restaurant"])

    def test_a_booking_number_from_the_search_saves_the_page(self):
        sent = []

        def opener(request, _):
            sent.append(request.full_url)
            return json.dumps({"code": 200, "data": '<option reservation_charge="0" value="7:00 pm">7:00 pm</option>'}).encode()

        url = GRAB.format("my")
        found = grab_dineout.booking_check(
            Namespace(url=url, date=DAY, time="19:00", people=2, locale="en", matched={"url": url, "chope_merchant_id": "sampleplace0326my"}),
            catalog=grab_dineout.GrabDineOutCatalog(opener=opener))
        self.assertTrue(found["slot_available"])
        self.assertFalse([one for one in sent if "dineout.grab.com" in one])

    def test_malaysia_and_vietnam_ask_grab(self):
        for market in ("MY", "VN"):
            self.assertIn("grab_dineout", registry.booking_sources("google_maps", market=market))


class VietnamMatchTest(unittest.TestCase):
    """Grab gives a pin with three decimals, a phone of the head office and the address in its own order."""

    def same(self, there, grab, phones=("+84 901 000 001", "+84901000002")):
        rows = [{"name": name, "address": address, "telephone": phone, "market": "VN", "geo": geo} for (name, address), phone, geo in zip(
            (there, grab), phones, ({"lat": 10.8017, "lng": 106.7484}, {"lat": 10.802, "lng": 106.749}))]
        return booking_compare._same_abroad(*rows)

    def test_one_door_and_the_main_part_of_the_name_are_one_restaurant(self):
        for there, grab in (
                (("Sample Fusion", "1F 16 Thảo Điền, An Khánh, Hồ Chí Minh"), ("Bếp Mẫu - Sample Fusion - Thảo Điền", "Lầu 1, Số 16 Đường Thảo Điền, P.An Khánh")),
                (("Sample Kitchen Estella Place", "88 Song Hành Xa Lộ Hà Nội, Bình Trưng"), ("Sample Kitchen - Estella Place", "L3-02 Tầng 3 Estella Place, 88 Song Hành")),
                (("Sample Bar - Sky Villas", "259 Điện Biên Phủ, Xuân Hòa"), ("Sample Bar - Điện Biên Phủ", "Sky Villas, 259 Điện Biên Phủ"))):
            self.assertTrue(self.same(there, grab), grab[0])

    def test_a_corner_with_two_doors_is_known_by_its_exact_spot(self):
        # The search by name gives an exact position and no phone. One side writes the name without the accent.
        spot = {"lat": 10.78125, "lng": 106.6971}
        there = {"name": "Sample Dining & Cafe - Pasteur", "address": "1Bis Pasteur, Sài Gòn", "telephone": "+84901000001", "geo": spot, "market": "VN"}
        grab = {"name": "Sample Dining & Café", "address": "39 Nguyễn Thị Minh Khai", "geo": {**spot, "lat": 10.78145}, "market": "VN"}
        self.assertTrue(booking_compare._same_abroad(there, grab))
        self.assertFalse(booking_compare._same_abroad(there, {**grab, "geo": {**spot, "lat": 10.7822}}))
        self.assertFalse(booking_compare._same_abroad(there, {**grab, "name": "Sample Bistro & Café"}))

    def test_another_door_or_another_shop_of_the_building_is_not(self):
        door = "171 Đồng Khởi, Sài Gòn"
        for there, grab in ((("Grand Hotel - Benkay", door), ("Grand Hotel - Hiroba", door)), (("Sample Bar", door), ("Other Bar", door)),
                            (("Sample Bar - Pasteur", "1 Phạm Ngọc Thạch, Sài Gòn"), ("Sample Bar", "39 Nguyễn Thị Minh Khai, Sài Gòn"))):
            self.assertFalse(self.same(there, grab), grab[0])


OPENRICE = "https://www.openrice.com/en/hongkong/r-sample-kitchen-r541080"


def openrice_check(slots=(), *, widget=True, dated=True, **changed):
    """`slots` are (time, seats left, disabled). `dated=False`: the search of that day leaves the place out."""
    sent = []
    row = {"poiId": 541080, "name": "Sample Kitchen"}
    if widget:
        row["tmBookingWidget"] = {
            "poiBookingInfo": {"minSeatPerBook": 2, "maxSeatPerBook": 12, "maxBookingDate": "2027-01-30"},
            "timeSlots": [{"timeSlot": t, "bookableSeats": left, "isDisabled": off} for t, left, off in slots]}

    def opener(request, _):
        sent.append(request.full_url)
        rows = [row] if dated or "bookingDate" not in request.full_url else []
        return json.dumps({"paginationResult": {"results": [{"poiId": 1, "name": "Other"}, *rows]}}).encode()

    args = Namespace(**{"url": OPENRICE, "date": DAY, "time": "19:00", "people": 2, "locale": "en", **changed})
    found = openrice.booking_check(args, catalog=openrice.OpenRiceCatalog(opener=opener))
    return found["slot_available"], found.get("availability_status"), found.get("availability_reason"), [s["time"] for s in found["slots"]], sent


class OpenRiceSeatsTest(unittest.TestCase):
    def test_the_day_and_the_party_are_asked(self):
        *answer, sent = openrice_check([("18:30", 9, False), ("19:00", 1, False), ("20:00", 9, True), ("20:30", 2, False)])
        self.assertEqual(answer, [False, None, None, ["18:30", "20:30"]])
        self.assertIn("bookingDate=2027-01-08", sent[0])
        self.assertIn("seat=2", sent[0])
        self.assertEqual(len(sent), 1)

    def test_one_read_holds_the_times_of_every_party(self):
        row = {"poiId": 541080, "name": "Sample Kitchen", "tmBookingWidget": {"poiBookingInfo": {"minSeatPerBook": 2}, "timeSlots": [
            {"timeSlot": "18:30", "bookableSeats": 9}, {"timeSlot": "19:00", "bookableSeats": 2}]}}
        catalog = openrice.OpenRiceCatalog(opener=lambda request, _: json.dumps({"paginationResult": {"results": [row]}}).encode())
        reads = catalog.seat_reads({"url": OPENRICE}, [DAY, "2027-01-09"], [2, 1, 3, 10])
        self.assertEqual(len(reads), 2)
        self.assertEqual({size: list(times) for (_, size), times in reads[0]().items()}, {2: ["18:30", "19:00"], 1: [], 3: ["18:30"], 10: []})

    def test_times_beyond_its_own_limits_are_not_offered(self):
        free = [("19:00", 99, False)]
        self.assertEqual(openrice_check(free)[0], True)
        self.assertEqual(openrice_check(free, people=20)[1:4], ("unavailable", "party_too_large", []))
        self.assertEqual(openrice_check(free, people=1)[1:4], ("unavailable", "party_too_small", []))
        self.assertEqual(openrice_check(free, date="2027-09-08")[1:4], ("not_open_yet", "after_the_last_day_on_sale", []))

    def test_no_time_is_full_only_when_the_times_are_marked_taken(self):
        self.assertEqual(openrice_check([("19:00", 0, True)])[:2], (False, "unavailable"))
        self.assertEqual(openrice_check()[:2], (None, "unknown"))
        self.assertEqual(openrice_check(dated=False)[:2], (None, "unknown"))
        self.assertEqual(openrice_check(widget=False)[2], "no_online_booking")

    def test_hong_kong_asks_openrice(self):
        self.assertIn("openrice", registry.booking_sources("google_maps", market="HK"))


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
