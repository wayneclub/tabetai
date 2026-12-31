"""Menu and exact-slot evidence at card preparation and publication."""
from concurrent.futures import Future
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.recommendation.preparation import _Reads
from tabetai.application.recommendation.publication import _food_match
from tabetai.domain.market_food import listing_matcher, menu_evidence
from tabetai.providers.adapters.google_maps import GoogleMapsCatalog, google_reserve


class FoodEvidence(TestCase):
    def test_section_only_on_an_actual_menu_and_not_in_ranking(self):
        match = listing_matcher("pizza", "US")
        item = {"section": "Neapolitan Pizza", "name": "Margherita"}
        info = {"menu": [item]}
        self.assertIsNone(menu_evidence(match, info))
        self.assertEqual(_food_match(match, {}, info)["food_match"]["basis"], "section")
        for source in ("delivery", "pickup", "review", "dish_hint", "option"):
            self.assertIsNone(menu_evidence(match, {"menu": [dict(item, source=source)]}, sections=True))
        info["menu"].append({"name": "Pizza Bianca"})
        self.assertEqual(_food_match(match, {}, info)["food_match"]["basis"], "menu")

    def test_secondary_category_is_only_a_listing(self):
        match = listing_matcher("pizza", "US")
        self.assertEqual(_food_match(match, {"categories": ["Italian","Pizza"]}, {})["food_match"]["basis"], "listing")
        self.assertEqual(_food_match(match, {}, {"reviews_recent": ["Pizza"]})["food_match"]["basis"], "unverified")

    def test_japanese_menu_match_is_opt_in(self):
        self.assertIsNone(listing_matcher("pizza", "JP"))
        menu = {"menu": [{"name": "チーズピザ"}]}
        self.assertEqual(menu_evidence(listing_matcher("pizza", "JP", for_menu=True), menu)["basis"], "menu")


class LinkedDining(TestCase):
    def setUp(self):
        self.day = "2027-01-08"
        self.link = "https://www.google.com/maps/reserve/v/dine/c/example"
        self.row = dict(url="example", provider="google_maps", google_reserve_url=self.link)
        self.args = SimpleNamespace(date=self.day, time="19:00")
        self.reads = _Reads(SimpleNamespace(args=self.args), None, None)
        self.future = self.reads.dining["example"] = Future()

    def test_no_wait_or_replacement_of_confirmed_time(self):
        days = [dict(date=self.day,times=[])]
        self.assertIs(self.reads._linked_days(self.row, {}, days), days)
        self.assertTrue(self.future.cancelled())
        self.future = self.reads.dining["example"] = Future()
        self.future.set_result((["19:00"], self.link))
        for day in (dict(date=self.day,times=["19:00"]), dict(date="2027-01-09",times=[])):
            self.assertIs(self.reads._linked_days(self.row, {}, [day])[0], day)
        info = {}
        self.reads._linked_days(self.row, info, days)
        self.assertEqual(self.row["available_times"], ["19:00"])
        self.assertEqual(info["booking_url"], self.link)

    @patch.object(google_reserve, "availability")
    def test_day_size_timezone_and_channel(self, read):
        result = dict(availability_status="available", party_size_matched=True, selected_party_size=2,
                      date=self.day, timezone="Asia/Tokyo", url=self.link,
                      slots=[dict(date=self.day,time="18:30"),dict(date="2027-01-09",time="19:00")])
        catalog = GoogleMapsCatalog()
        def lookup():
            return catalog.linked_dining(self.row,self.day,"19:00",2,"JP",100)
        read.return_value = result
        self.assertEqual(lookup(), (["18:30"], self.link))
        for change in (dict(timezone=None), dict(selected_party_size=None), dict(selected_party_size=4),
                       dict(party_size_matched=False), dict(date="2027-01-09")):
            read.return_value = {**result, **change}
            self.assertIsNone(lookup())
        read.reset_mock()
        self.row["google_reserve_url"] = "https://example.org"
        self.assertIsNone(lookup())
        read.assert_not_called()

    def test_expired_optional_request_does_not_send_or_affect_later_reads(self):
        from tabetai.providers.transport import web
        from contextlib import nullcontext
        import urllib.request
        req = urllib.request.Request("https://example.org/")
        with patch.object(web, "turn", return_value=nullcontext()), patch.object(web, "once") as send:
            with web.read_until(0), self.assertRaises(TimeoutError):
                with web.urlopen(req, 10):
                    self.fail("expired")
            send.assert_not_called()
            with web.urlopen(req, 10):
                pass
            send.assert_called_once_with(req, 10, follow=True)
