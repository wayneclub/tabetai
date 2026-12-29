"""Read-only provider contracts. No real booking or queue entries."""
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.destination import resolve
from tabetai.domain.market_directory import MARKET_DIRECTORY, OPENTABLE_SUFFIXES
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import catchtable, naver, opentable
from tabetai.providers.markets import choose, route


class Discovery(TestCase):
    def test_directory(self):
        self.assertEqual(len(MARKET_DIRECTORY), 156)
        for code, (_, currency) in MARKET_DIRECTORY.items():
            with self.subTest(code=code):
                self.assertEqual(resolve("Example", code)["currency"], currency)
                self.assertEqual(choose("Example", code, provider="opentable"), (code, "opentable"))
                self.assertEqual(route(code, "discover").direct.count("opentable"), int(code != "KR"))
        self.assertEqual(resolve("Berlin, Germany")["market"], "DE")
        self.assertEqual(resolve("Portland, OR")["market"], "US")
        with self.assertRaises(ValueError):
            resolve("Example", "ZZ")

    def test_non_us_query_and_foreign_namesake(self):
        cat = opentable.create_catalog()
        item = {"restaurantId": 12345, "name": "Example", "coordinates": {"latitude": 25, "longitude": 121}}
        payload = {"data": {"restaurantSearchV2": {"searchResults": {"restaurants": [item]}}}}
        with patch.object(cat, "_listing_payload", return_value=payload) as read:
            self.assertEqual(cat._listings(SearchQuery(area="Seoul", market="KR"), {"lat": 37.56, "lng": 126.98}), [])
        variables, host = read.call_args.args
        self.assertEqual((host, variables["countryCode"], variables["tld"]), ("www.opentable.com", "KR", "com"))
        self.assertIsNone(opentable._price_ids("TW", 500, 1000))
        self.assertEqual(opentable.price_text("£41 and over"), "£41+")
        self.assertEqual(opentable.price_text("$240 and under", "HK$"), "≤HK$240")
        self.assertEqual(opentable.price_text("THB501 to THB1000", "?"), "THB501–1000")
        self.assertEqual(opentable.price_text("€31 to €50"), "€31–50")

    def test_naver_trends_and_theme(self):
        rows = [{"id": "1234567", "name": "A", "naverBookingBusinessId": "../x"},
                {"id": "1234568", "name": "B", "naverBookingBusinessId": "12345",
                 "listBadges": [{"key": "WEEKLY_SURGE_RESERVATION", "text": "주간예약급상승"}]}]
        with patch.object(naver.client, "list_restaurants", return_value={"items": rows}) as read:
            found = naver.create_catalog().search(SearchQuery(area="聖水洞", market="KR", keyword="約會", sort="trending"))
        self.assertEqual(read.call_args.args[0], "성수동 데이트 맛집")
        self.assertEqual(found[0]["naver_booking_url"], "https://booking.naver.com/booking/6/bizes/12345")
        self.assertNotIn("naver_booking_url", found[1])
        self.assertNotIn("naver_badges", naver._signals({"listBadges": [{"key": "WEEKLY_SURGE_COUPON"}]}))

    def test_remote_waiting_needs_explicit_global_support(self):
        shop = dict(alias="example_shop", shopStatus="REGISTERED", serviceTypes=["WAITING_GLOBAL"])
        self.assertNotIn("remote_waitlist_url", catchtable._detail_row(shop))
        shop["serviceTypes"].append("REMOTE_WAITING_GLOBAL")
        row = catchtable._detail_row(shop)
        self.assertEqual(row["remote_waitlist_url"], "https://www.catchtable.net/shop/example_shop")
        self.assertNotIn("remote_waitlist_url", catchtable._detail_row(dict(shop, shopStatus="CLOSED")))

    def test_country_sites_keep_their_host_and_drop_parameters(self):
        from tabetai.providers import registry
        from tabetai.providers.opentable_links import booking_link
        for suffix in OPENTABLE_SUFFIXES:
            url = f"https://www.opentable.{suffix}/r/example"
            self.assertEqual(registry.resolve(url=url).name, "opentable")
            self.assertEqual(booking_link(url + "?date=example"), url)
        self.assertIsNone(booking_link("https://www.opentable.co.uk.example.org/r/example"))

    def test_waitlist_handoff_is_branch_specific(self):
        from tabetai.application.integration.combined import completed
        url = "https://www.catchtable.net/shop/example"
        page = dict(provider="catchtable", url=url, remote_waitlist_url=url)
        self.assertNotIn("remote_waitlist_url", completed({}, [page]))
        self.assertNotIn("remote_waitlist_url", completed({}, [dict(page, proven=True, url=url+"2")]))
        self.assertEqual(completed({}, [dict(page, proven=True)])["remote_waitlist_url"], url)
