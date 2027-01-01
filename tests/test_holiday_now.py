"""Offline going-now regression at a fixed local instant; not a historic provider recording."""
import io
import json
import sys
from contextlib import redirect_stdout
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from tabetai.application.integration.combined import OtherSources, completed
from tabetai.application.integration.google_facts import GoogleFacts
from tabetai.domain.food_hours import contradicts_seat, restaurant_visit, with_seat
from tabetai.entry import main
from tabetai.ports.catalog import SearchQuery

DAY = "2027-01-01"
OPEN = {"status": "special", "intervals": [[360, 600]]}


class Catalog:
    """Fifteen fictitious LA branches. Only branch 1 sells the requested time."""
    def __init__(self, *, has_seat=True, hours="Daily 06:00-20:00"):
        self.has_seat, self.hours = has_seat, hours

    def search_page(self, q):
        return self.search(q), False

    def search(self, q):
        return [dict(id=str(n), url=f"https://example.invalid/place/{n}", name=f"Sample Cafe {n}",
                     provider="opentable", market="US", rating=4.6, reviews=250,
                     geo={"lat": 34.04 + n * .002, "lng": -118.26},
                     area_genre="Los Angeles / Cafe", cuisine="Cafe", available_times=["07:00"] if self.has_seat and n == 1 and q.vacancy_date else [])
                for n in range(1, 16)]

    def enrich(self, row, locale, **options):
        return {"hours": self.hours, "online_booking": True,
                "reviews_recent": [{"excerpt": "Sample review", "rating": 4}]}

    def availability_slots(self, *args, **kw):
        return []


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2027, 1, 1, 6, 30, tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(tz)


def simulate(confirmed=4, *, has_seat=True, hours="Daily 06:00-20:00", lang="zh-TW", with_delivery=False, confirmed_only=False):
    primary = Catalog(has_seat=has_seat, hours=hours)
    q = SearchQuery(market="US", area="Los Angeles")
    # Distinct URLs on a second catalog require the real same-branch resolver.
    # None of the Google listings carries a booking time.
    listing = [{**row, "provider": "google_maps", "url": f"https://example.invalid/map/{row['id']}",
                "available_times": [], "dated_hours": {DAY: OPEN}}
               for row in primary.search(q)[1:1 + confirmed]]
    maps = SimpleNamespace(listing=lambda query: listing)
    others = OtherSources({"google_maps": maps}, q)
    others.wait_pages(1)
    with TemporaryDirectory() as out:
        argv = ["tabetai", "recommend", "--area", "Los Angeles", "--market", "US", "--now",
                "--lang", lang, "--also", "all", "--photos", "5", "--with-compare", "--out-dir", out]
        if with_delivery:
            from tests.test_next_five import Host
            host = Host(lambda decision: list(range(decision["count"])))
            argv.extend(["--muse-assist", str(Path(out) / "host")])
        else:
            host = None
        if confirmed_only:
            argv.append("--confirmed-only")
        capture = io.StringIO()
        with patch.object(sys, "argv", argv), patch("datetime.datetime", Clock), \
                patch("tabetai.entry.warm"), patch("tabetai.commands.recommendation._sources", return_value=(primary, others)), \
                patch("tabetai.commands.recommendation._google_facts", return_value=None), \
                patch("tabetai.application.host.card_assist.Exchange", return_value=host), redirect_stdout(capture):
            main()
        delivery = json.loads(capture.getvalue())  # CLI completes with a JSON response.
        saved = json.loads((Path(out) / "recommend-summary.json").read_text())
        if with_delivery:
            names = {row["name"] for row in saved["alternatives"]}
            if host.asked.get("decision"):
                assert not names.intersection(row["name"] for row in host.asked["decision"]["candidates"])
            # Comparison and recommendation files are the real published
            # artifacts, not a rendering of the independent leads.
            if saved.get("compare_html"):
                html = Path(saved["compare_html"]).read_text()
                assert not any(f">{name}<" in html for name in names)
            for row in saved["restaurants"]:
                html = Path(row["card_html"]).read_text()
                assert '<button type="button" class="avchip' not in html
        return (saved, delivery) if with_delivery else saved


class HolidayRunTest(TestCase):
    def test_one_seat_four_verified_branch_schedules_no_invented_slots(self):
        result = simulate()
        self.assertEqual((result["query"]["date"], result["query"]["time"]), (DAY, "07:00"))
        places = result["restaurants"]
        self.assertEqual(len(places), 5)
        self.assertEqual(sum(row["requested_slot"] == "available" for row in places), 1)
        self.assertTrue(all(row["open_then"]["status"] == "open" for row in places))

    def test_partial_is_reported_without_unknown_cards(self):
        result = simulate(1)
        self.assertEqual(len(result["restaurants"]), 2)
        self.assertEqual(result["delivery_metrics"]["unfilled"], 3)
        self.assertTrue(result["discovery"]["hours_unconfirmed"])


class BranchEvidenceTest(TestCase):
    def test_last_week_does_not_shadow_today_and_conflict_is_unknown(self):
        row = {"provider": "opentable", "dated_hours": {DAY: OPEN}}
        other_date = {"google": {"dated_hours": {"2027-01-03": {"status": "closed"}}}}
        self.assertEqual(restaurant_visit(row, other_date, DAY, "07:00", "US")["status"], "open")
        conflict = {"google": {"dated_hours": {DAY: {"status": "closed"}}}}
        visit = restaurant_visit(row, conflict, DAY, "07:00", "US")
        self.assertTrue(contradicts_seat(visit))
        self.assertEqual(with_seat(visit, {"available_times": ["07:00"]}, "07:00")["status"], "unknown")
        self.assertTrue(contradicts_seat(restaurant_visit({}, conflict, DAY, "07:00", "US")))

    def test_disagreeing_map_listing_and_detail_cannot_confirm_open(self):
        listing, detail = Future(), Future()
        listing.set_result({"dated_hours": {DAY: {"status": "closed"}}})
        detail.set_result({"dated_hours": {DAY: OPEN}})
        facts = GoogleFacts(None, None)
        facts._places["shop"], facts._stars["shop"] = listing, detail
        visit = restaurant_visit({}, {"google": facts.opening("shop")}, DAY, "07:00", "US")
        self.assertTrue(contradicts_seat(visit))
        self.assertEqual(visit["status"], "unknown")

    def test_unproven_or_failed_source_cannot_supply_special_hours(self):
        page = {"provider": "google_maps", "url": "https://example.invalid/map", "dated_hours": {DAY: OPEN}}
        for candidate in (page, {**page, "same_place": True, "state": "failed"}):
            result = restaurant_visit({}, completed({}, [candidate]), DAY, "07:00", "US")
            self.assertEqual(result["status"], "unknown")

    def test_holiday_without_special_evidence_and_incomplete_labels(self):
        from tabetai.application.recommendation.enrichment import _Enrichment
        self.assertEqual(_Enrichment._labels(None, {"name": "Sample", "cuisine": None}), ["Sample"])
        row = {"hours": "Daily 06:00-20:00"}
        self.assertEqual(restaurant_visit(row, {}, DAY, "07:00", "US")["status"], "unknown")
        self.assertEqual(restaurant_visit(row, {}, "2027-01-08", "07:00", "US")["status"], "open")

    def test_known_pause_skips_both_operations(self):
        calls = []
        partner = SimpleNamespace(counterpart=lambda *args: calls.append("counterpart"),
                                  seats=lambda *args: calls.append("seats"))
        sources = OtherSources({}, SearchQuery(market="US", area="Los Angeles"),
                               partners={"resy": partner}, states={"resy": "paused"})
        row = Catalog().search(SearchQuery())[0]
        self.assertEqual(sources.matches(row, {}, "en"), [])
        self.assertEqual(sources.seat_times({**row, "provider": "resy"}, {}, "en", DAY, 2, "07:00"), [])
        self.assertEqual(calls, [])
