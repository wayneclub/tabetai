"""Offline cross-provider acceptance using fictional records only."""

import sys
from argparse import Namespace
from copy import deepcopy
from itertools import permutations
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.transport.errors import status_error
from tabetai.application.integration.booking_compare import compare_booking
from tabetai.application.integration.combined import OtherSources
from tabetai.application.integration.records import booking_record, card_data
from tabetai.domain.venue_data import combine, seats
from tabetai.ports.catalog import SearchQuery

NOW = "2026-12-23T09:00:00Z"
ARGS = Namespace(date="2027-02-01", people=2, time="19:00", allergy="shrimp", locale="tw")


def place(provider, **extra):
    url = f"https://{provider}.example/shop"
    return dict(
        {
            "provider": provider,
            "id": "101",
            "name": "山田屋 本店",
            "url": url,
            "booking_url": url + "/book",
            "geo": {"lat": 35.0, "lng": 139.0},
            "checked_at": NOW,
        },
        **extra,
    )


class VenueDataTest(TestCase):
    def test_one_google_rating_survives_both_seller_orders(self):
        direct = place("google_maps", rating=4.6, reviews=110, proven=True)
        copy = place("inline", rating=4.5, reviews=100, rating_source="google_maps", proven=True)
        for lead, other in ((direct, copy), (copy, direct)):
            merged = combine(lead, [other])
            self.assertEqual(set(merged["ratings"]), {"google_maps"})
            self.assertEqual(merged["ratings"]["google_maps"]["reviews"], 110)
            self.assertEqual(set(merged["sources"]), {"google_maps", "inline"})

    def test_explicit_location_conflict_vetoes_shared_phone_and_position(self):
        for key in ("branch", "floor", "ward"):
            with self.subTest(key=key):
                main = place("tabelog", telephone="0123456789", **{key: "A"})
                other = place("demo", telephone="0123456789", **{key: "B"})
                self.assertEqual(list(combine(main, [other])["sources"]), ["tabelog"])

    def test_order_provenance_priority_and_removal(self):
        main = place("tabelog", rating=3.6, telephone="main", budget_lunch=3000)
        a = place("ikyu", rating=4.5, address="A", telephone="other", hours="closed", budget_dinner=4000)
        b = place("tablecheck", address="B", budget_dinner=5000)
        c = place("new", address="C")
        original = deepcopy([main, a, b, c])
        out = combine(main, [a, b, c])
        for order in permutations([a, b, c]):
            self.assertEqual(combine(main, order), out)
        self.assertEqual(original, [main, a, b, c])
        self.assertEqual(out["main"], "tabelog:101")
        facts = out["facts"]
        self.assertEqual(
            facts["address"], {"value": "A", "provider": "ikyu", "url": a["url"], "checked_at": NOW}
        )
        self.assertEqual(facts["telephone"]["value"], "main")
        self.assertNotIn("hours", facts)
        self.assertEqual(facts["budget_lunch"]["value"], 3000)
        self.assertEqual(facts["budget_dinner"]["value"], 5000)
        self.assertEqual(out["ratings"]["ikyu"]["rating"], 4.5)
        self.assertNotIn("rating", facts)
        self.assertNotIn("ikyu", str(combine(main, [b, c])))

    def test_a_confirmed_tabelog_address_leads_for_any_picked_seller(self):
        shown = {"address": "難波中2-4-4"}
        main, other = place("ikyu", **shown), place("tabelog", address="難波中2-4-17")
        row, display = card_data(main, shown, [other], ARGS, "tabelog", None)
        self.assertEqual(display["address"], "難波中2-4-17")
        conflict = next(c for c in row["venue"]["conflicts"] if c["fact"] == "address")
        self.assertEqual([v["provider"] for v in conflict["values"]], ["tabelog", "ikyu"])
        _, alone = card_data(main, shown, [place("demo", address="難波中2-4-17")], ARGS, "tabelog", None)
        self.assertEqual(alone["address"], "難波中2-4-4")

    def test_unproven_and_branch_conflicts_share_nothing(self):
        main = place("tabelog")
        self.assertEqual(
            combine(main, [place("demo", geo=None), place("ikyu", name="山田屋 2号店")]), combine(main, [])
        )

    def test_prices_rules_and_photos_are_not_mixed(self):
        first = place("tabelog", courses=[{"name": "A", "price_jpy": 0}], hero_photo_urls=["one"])
        second = place(
            "new",
            courses=[
                {"name": "B", "price_jpy": 5600, "tax": "included"},
                {"name": "B", "price_jpy": 5600, "tax": "excluded"},
            ],
            rules={"cancellation": "B only", "guest_booking": False},
            hero_photo_urls=list("abcde"),
        )
        data = combine(first, [second])
        a, b = data["offers"]
        self.assertNotIn("price_jpy", a["courses"][0])
        self.assertNotIn("rules", a)
        self.assertEqual(b["rules"]["cancellation"], "B only")
        self.assertEqual(b["booking_url"], second["booking_url"])
        self.assertEqual([x["tax"] for x in b["courses"]], ["included", "excluded"])
        self.assertEqual(data["facts"]["photos"]["value"], list("abcde"))

    def test_no_negative_inference_from_failure(self):
        for state in ("paused", "refused", "failed", "not_read"):
            data = combine(place("a"), [place("b", state=state, address="not usable")])
            self.assertEqual(data["sources"]["b"]["state"], state)
            self.assertNotIn("address", data["facts"])
            self.assertEqual(len(data["offers"]), 1)
            self.assertEqual(data["offers"][0]["seats"]["state"], "not_checked")

    def test_booking_form_does_not_erase_detail_warnings(self):
        row = place("demo", courses=[{"name": "海老"}])
        check = {"checked_at": NOW, "available_times": ["19:00"], "form": {"plans": [{"name": "A"}]}}
        result = booking_record(row, check, ARGS, NOW)
        self.assertTrue(result["diet_evidence"]["allergy"])
        self.assertEqual(result["courses"], [{"name": "A"}])
        self.assertEqual(result["seat_observation"]["state"], "exact_available")

    def test_local_diet_evidence_is_additive(self):
        row, info = card_data(
            place("tabelog"),
            {"courses": [{"name": "海老"}]},
            [place("new", address="A", courses=[{"name": "えびの天ぷら"}])],
            ARGS,
            "tabelog",
            [],
        )
        data = row["venue"]
        self.assertEqual(set(data["diet_evidence"]), {"tabelog", "new"})
        self.assertEqual(info["address"], "A")
        self.assertEqual(info["courses"], [{"name": "海老"}])
        self.assertEqual(data["diet_evidence"]["new"]["provider"], "new")

    def test_seat_states_require_fresh_matching_context(self):
        context = dict(date=ARGS.date, time=ARGS.time, people=ARGS.people)
        for state, update in [
            ("exact_available", {"slots": [{"time": "19:00"}]}),
            ("nearby_available", {"slots": ["19:30"]}),
            ("day_available", {"date_available": True}),
            ("unavailable", {"slot_available": False}),
            ("not_checked", {"slots": ["19:00"], "people": 3}),
            ("not_checked", {"slots": ["19:00"], "checked_at": "2026-12-23T08:58:29Z"}),
            ("not_checked", {"times_status": "times_not_shown"}),
            ("unsupported", {"availability_status": "unsupported"}),
            ("failed", {"availability_status": "failed"}),
        ]:
            result = seats({**context, "checked_at": NOW, **update}, as_of=NOW, **context)
            self.assertEqual(result["state"], state, update)

    def test_reference_page_reused_and_courses_only_on_request(self):
        source = Mock(spec=["listing", "identity", "courses"])
        source.listing.return_value = [place("demo", geo=None)]
        source.identity.return_value = place("demo", address="A", menu=[{"name": "海老"}])
        source.courses.return_value = [{"name": "menu", "price_jpy": 3400}]
        others = OtherSources({"demo": source}, SearchQuery())
        self.assertTrue(others.arrived(1))
        first = others.matches(place("main"), {}, "tw")
        self.assertEqual(first[0]["address"], "A")
        self.assertNotIn("courses", first[0])
        row, _ = card_data(place("main"), {}, first, ARGS, "main", [])
        self.assertTrue(row["venue"]["diet_evidence"]["demo"]["value"]["allergy"])
        self.assertEqual(row["venue"]["offers"][1]["menu"], [{"name": "海老"}])
        source.courses.assert_not_called()
        self.assertEqual(
            others.matches(place("main"), {}, "tw", courses=True)[0]["courses"], source.courses.return_value
        )
        source.courses.assert_called_once()

    def test_refusal_blocks_subsequent_reads(self):
        source = Mock(spec=["listing", "identity", "courses"])
        source.listing.return_value = [place("demo", geo=None)]
        source.identity.side_effect = status_error("", 429, "paused", None)
        others = OtherSources({"demo": source}, SearchQuery())
        self.assertTrue(others.arrived(1))
        for _ in range(2):
            self.assertEqual(others.matches(place("main"), {}, "tw", courses=True), [])
        source.identity.assert_called_once()
        source.courses.assert_not_called()
        self.assertEqual(others.report()["demo"], "paused")

    def test_one_pick_keeps_day_only_separate_and_never_forwards_a_plan(self):
        providers = {}
        for name, answer in [
            ("tabelog", {"slot_available": False}),
            ("demo", {"slots": ["19:00"], "slot_available": True}),
            ("day", {"date_available": True}),
            ("broken", {}),
        ]:
            cat = Mock(spec=["detail", "search"])
            cat.detail.return_value = place(name)
            cat.search.return_value = [place(name)]
            check = Mock(
                return_value={
                    **answer,
                    "form_url": place(name)["booking_url"],
                    "form": {"plans": [{"name": name, "price_jpy": 1000}]},
                }
            )
            if name == "broken":
                check.side_effect = OSError("offline")
            providers[name] = (cat, check)
        args = Namespace(
            **vars(ARGS), url=place("tabelog")["url"], plan_id="only-main", cookie_file="ignored"
        )
        result = compare_booking(args, providers=providers)
        self.assertEqual(result["available_providers"], ["demo"])
        offers = {o["provider"]: o for o in result["venue"]["offers"]}
        self.assertEqual(offers["demo"]["seats"]["state"], "exact_available")
        self.assertEqual(offers["day"]["seats"]["state"], "day_available")
        self.assertEqual(offers["tabelog"]["seats"]["state"], "unavailable")
        self.assertEqual(result["venue"]["sources"]["broken"]["state"], "failed")
        other = providers["demo"][1].call_args.args[0]
        self.assertIsNone(other.plan_id)
        self.assertFalse(hasattr(other, "cookie_file"))
        self.assertFalse(hasattr(other, "allergy"))


class GainMeasurementTest(TestCase):
    def test_stopping_rule_requires_multiple_cities_days_and_unique_places(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        from measure_venue_gain import measure

        samples = []
        for i in range(50):
            main = place("tabelog", id=str(i))
            other = place("demo", courses=[{"name": "Course"}] if i < 4 else [])
            samples.append((str(i % 5), str(i % 2), combine(main, [other])))
        self.assertEqual(measure(samples[:49] * 2)["decision"], "insufficient")
        self.assertEqual(measure(samples)["decision"], "stop")
        samples.append(
            ("4", "1", combine(place("tabelog", id="49"), [place("new", courses=[{"name": "Set"}])]))
        )
        result = measure(samples)
        self.assertEqual((result["chosen"], result["fraction"], result["decision"]), (50, 0.1, "review"))
