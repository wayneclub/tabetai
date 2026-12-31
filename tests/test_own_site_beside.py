"""Abroad the booking page on a restaurant's own site answers beside the platforms."""

import unittest
from argparse import Namespace
from unittest.mock import patch

from tabetai import cli
from tabetai.application.integration.booking_compare import compare_booking
from tabetai.application.integration.official_check import beside_platforms, platform_reader
from tabetai.application.workspace.waitlist import _compared
from tabetai.domain.values import utc_now_iso
from tabetai.presentation.muse.sellers import render_sellers
from tabetai.providers.adapters.official_site import booking_links

DAY, SITE = "2099-01-14", "https://sample-bistro.example/"
PLACE = {"id": "map1", "name": "Sample Bistro", "address": "1 Rue Exemple, 75001 Paris, France", "telephone": "+33 1 00 00 00 01",
         "geo": {"lat": 48.86, "lng": 2.34}, "url": "https://maps.google.com/?cid=1", "official_url": SITE}
FORK = "https://www.thefork.com/restaurant/sample-bistro-r1"


class Catalog:
    def __init__(self, rows, page=None):
        self.rows, self.page = rows, page

    def search(self, query):
        return self.rows

    def detail(self, url, locale):
        return self.page or self.rows[0]

    def restaurant_id(self, url):
        return url.rsplit("/", 1)[-1]


def seats(*times, wanted="19:00"):
    return lambda args: {"date": args.date, "time": args.time, "people": args.people, "checked_at": utc_now_iso(),
                         "slots": [{"time": time} for time in times], "slot_available": wanted in times,
                         "availability_status": "available" if times else "unavailable", "form_url": getattr(args, "url", None)}


def widget(*times):
    def read(link, place, args):
        state = "exact_available" if args.time in times else "nearby_available" if times else "unavailable"
        return {"state": state, "url": link["url"], "form_url": link["url"], "checked_at": utc_now_iso(), "guest_booking": True,
                "slots": [{"time": time} for time in times], "match": {"by": "official_site", "name": place["name"]}}
    return read


def compare(html, *, fork=None, readers=None, place=PLACE, **asked):
    def fetch(url, **_):
        if isinstance(html, Exception):
            raise html
        return html
    providers = {"google_maps": (Catalog([place]), None), "thefork": (fork or Catalog([]), seats("20:00"))}
    args = Namespace(**{"name": "Sample Bistro", "url": None, "area": "Paris, France", "market": "FR", "date": DAY, "time": "19:00",
                        "people": 2, "locale": "en", **asked})
    return compare_booking(args, providers=providers, primary="google_maps",
                           own_site=lambda *a: beside_platforms(*a, find=lambda url, venue: booking_links(url, venue, fetch),
                                                                readers=readers or {"zenchef": widget("19:00", "20:00")}))


def zenchef(*ids):
    return "".join(f'<a href="https://bookings.zenchef.com/results?rid={one}">Book</a>' for one in ids)


class OwnSiteBesidePlatformsTest(unittest.TestCase):
    def test_a_table_sold_only_on_the_own_site_can_be_chosen(self):
        found = compare(zenchef(100001))
        self.assertEqual(found["available_providers"], ["zenchef"])
        self.assertEqual([(c["provider"], c["login_required"]) for c in found["choices"]], [("zenchef", False)])
        self.assertTrue(found["providers"]["zenchef"]["own_site"])
        self.assertEqual(found["official_site"], {"state": "exact_available", "url": SITE})
        self.assertTrue(_compared(found, {"url": None})["available"])

    def test_both_sellers_are_on_the_card(self):
        found = compare(zenchef(100001), fork=Catalog([{**PLACE, "url": FORK}]), time="20:00")
        self.assertEqual({c["provider"] for c in found["choices"]}, {"thefork", "zenchef"})
        page = render_sellers(Namespace(lang="en"), found, {"thefork": "TheFork"})
        self.assertIn("Zenchef", page)

    def test_a_full_page_is_an_answer_and_no_choice(self):
        found = compare(zenchef(100001), readers={"zenchef": widget()})
        self.assertEqual((found["choices"], found["providers"]["zenchef"]["seats"]["state"]), ([], "unavailable"))
        self.assertEqual(_compared(found, {"url": None})["availability_status"], "unavailable")

    def test_a_site_that_cannot_be_read_is_never_full(self):
        for error, state in ((OSError("down"), "failed"), (type("Refused", (OSError,), {"code": 403})(), "refused")):
            found = compare(error)
            self.assertEqual((found["official_site"]["state"], found["choices"]), (state, []))
            self.assertEqual(_compared(found, {"url": None})["unchecked_providers"], {"official_site": state})

    def test_two_widgets_without_a_name_prove_nothing(self):
        found = compare(zenchef(100001, 100002))
        self.assertNotIn("zenchef", found["providers"])
        self.assertEqual(found["official_site"]["state"], "branch_not_proven")

    def test_the_link_on_the_site_finds_a_platform_that_the_search_missed(self):
        page = {**PLACE, "id": None, "url": FORK}
        found = compare(f'<a href="{FORK}">Book</a>', fork=Catalog([], page), time="20:00")
        self.assertEqual((found["available_providers"], found["official_site"]["state"]), (["thefork"], "only_platforms"))
        other = {**page, "name": "Another Place", "address": "9 Rue Autre, 75009 Paris", "telephone": "+33 1 00 00 00 09", "geo": {"lat": 48.88, "lng": 2.36}}
        found = compare(f'<a href="{FORK}">Book</a>', fork=Catalog([], other), time="20:00")
        self.assertEqual(found["providers"]["thefork"]["status"], "not_found")

    def test_a_place_without_a_site_asks_nothing_more(self):
        self.assertNotIn("official_site", compare("", place={**PLACE, "official_url": None}))

    def test_a_linked_platform_outside_the_route_is_proven_by_its_page(self):
        link = '<a href="https://www.sevenrooms.com/reservations/samplebistro">Book</a>'
        reader = platform_reader(lambda: Catalog([], {**PLACE, "id": None, "url": "https://www.sevenrooms.com/reservations/samplebistro"}), seats("19:00"))
        self.assertEqual(compare(link, readers={"sevenrooms": reader})["available_providers"], ["sevenrooms"])

    def test_japan_keeps_its_own_step(self):
        self.assertIsNone(cli._own_site("JP"))
        with patch.object(cli, "_site_readers", return_value={}):
            self.assertTrue(callable(cli._own_site("FR")))


if __name__ == "__main__":
    unittest.main()
