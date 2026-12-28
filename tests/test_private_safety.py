from unittest import TestCase
from argparse import Namespace
from tabetai.domain.venue import same_listing, same_place
from tabetai.domain.venue_data import combine
from tabetai.application.workspace.bookings import _find_booking
from tabetai.application.integration.records import booking_record
from tabetai.application.integration.booking_compare import _choice


class Safety(TestCase):
    def test_branch_conflict_vetoes_shared_phone_and_proven_link(self):
        shop = dict(name="Seoul Cafe", branch="A", telephone="03-0000-1111",
                    geo={"lat":35.6, "lng":139.7}, provider="a", url="a")
        other = dict(shop, branch="B", provider="b", url="b", proven=True)
        self.assertFalse(same_listing(shop, other))
        self.assertNotIn("b", combine(shop, [other])["sources"])

    def test_namespace_and_korean_alias(self):
        a = dict(market="KR", provider="x", name="Seoul", name_ko="서울식당", id="77",
                 geo={"lat":37.5, "lng":127.0})
        b = dict(a, name="서울식당", name_ko=None, provider="y")
        self.assertIs(same_place(a, b), True)
        self.assertIs(same_place(a, dict(b, market="JP")), False)
        self.assertIs(same_place(a, dict(a, id="78")), False)
        self.assertIsNot(same_place({"id":"77","provider":"x"}, {"id":"77","provider":"y"}), True)

    def test_duplicate_and_conflicting_receipt_targets(self):
        row = dict(record_id="demo", booking_number="one", version=1)
        with self.assertRaises(ValueError):
            _find_booking([row, row], Namespace(id="demo"))
        with self.assertRaises(ValueError):
            _find_booking([row], Namespace(id="demo", booking_number="two"))

    def test_stale_or_foreign_check_must_not_supply_terms_or_request_link(self):
        args = Namespace(date="2030-01-01", time="18:00", people=2)
        now = "2029-12-01T10:00:00Z"
        for bad in ({"checked_at":"2029-12-01T09:58:29Z"}, {"date":"2030-02-01"},
                    {"provider":"different"}, {"people":3}, {"time":"19:00"}, {"checked_at":None}):
            check = dict({"checked_at":now, "form":{"plans":[{"name":"A"}]}, "slots":["18:00"]}, **bad)
            result = booking_record(dict(provider="demo", url="x"), check, args, now)
            self.assertEqual(result["seat_observation"]["state"], "not_checked")
            self.assertFalse(result["courses"])
            self.assertIsNone(_choice("demo", {"seats":result["seat_observation"],
                              "to_confirm":["send_request"], "form_url":"x"}, check, args))

    def test_deadline_needs_zone_and_not_expired(self):
        from tabetai.domain.venue_data import deadline_state
        for text, expected in (("2030-01-01 19:00 JST","open"), ("2030-01-01T09:00:00Z","elapsed"),
                               ("2030-01-01 19:00","unknown"), (None,"unknown")):
            self.assertEqual(deadline_state(text,"2030-01-01T09:00:00Z"), expected)

    def test_foreign_availability_is_not_relabelled(self):
        from tabetai.application.integration.records import card_data
        from tabetai.domain.values import utc_now_iso
        args = Namespace(date="2030-01-01", time="18:00", people=2)
        for bad in ({"provider":"other"}, {"people":3}, {"id":"wrong"}):
            day = dict({"date":args.date, "checked_at":utc_now_iso(), "times":["18:00"]}, **bad)
            row, _ = card_data(dict(provider="demo", id="right", url="a", name="Demo"), {},
                               [], args, "demo", [day])
            self.assertEqual(row["venue"]["offers"][0]["seats"]["state"], "not_checked")

    def test_named_lookup_proof_stays_on_one_provider(self):
        from tabetai.application.search.by_name import find
        from types import SimpleNamespace
        def catalog(label):
            return SimpleNamespace(search_matches_names=True,
                                   search=lambda q: [{"name":"Demo", "url":"same"}],
                                   identity=lambda r, locale: {"name_ko":label})
        result = find("서울식당", "서울", {"a":catalog("서울식당"), "b":catalog("다른집")}, market="KR")
        self.assertEqual([p["provider"] for p in result["places"]], ["a"])
        self.assertEqual(result["places"][0]["name_ko"], "서울식당")
        self.assertEqual(result["possible"][0]["provider"], "b")
