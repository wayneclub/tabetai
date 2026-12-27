"""Characterization tests for the existing Muse entry points. No live requests."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools/tabetai_cli.py"
sys.path.insert(0, str(ROOT / "src"))
from tabetai import cli
from tabetai.application import recommendation
from tabetai.application.search import availability
from tabetai.providers.adapters import tabelog
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card

os.environ["TABETAI_GOOGLE"] = "0"  # no test may reach Google


def run_cli(*args):
    return subprocess.check_output([sys.executable, str(CLI), *args], text=True)


class MuseContractTest(unittest.TestCase):
    def test_cli_commands(self):
        help_text = run_cli("--help")
        for command in ("search", "detail", "card", "recommend", "render-summaries",
                        "compare", "favorite", "vacancy", "success-card", "waitlist"):
            self.assertIn(command, help_text)

    def test_booking_receipt_is_local_and_display_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "booking-success-card.html"
            booking = json.loads((ROOT / "tabelog/examples/booking-example.json").read_text())
            source = Path(tmp) / "booking.json"
            source.write_text(json.dumps(booking))
            result = json.loads(run_cli("success-card", "--booking-json",
                               str(source),
                               "--out", str(out), "--lang", "en"))
            self.assertEqual(result["booking_number"], "EXAMPLE123")
            html = out.read_text()
            for value in ("EXAMPLE123", "Example Sushi Ginza"):
                self.assertIn(value, html)
            self.assertNotIn("booking_action", html)

    def test_waitlist_round_trip_does_not_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = str(Path(tmp) / "waitlist.json")
            prefix = ("waitlist", "--file", state)
            added = json.loads(run_cli(*prefix, "add", "--name", "Sample",
                                      "--date", "2027-01-05", "--time", "12:00"))
            self.assertEqual(added["added"]["status"], "watching")
            self.assertEqual(json.loads(run_cli(*prefix, "list"))["count"], 1)
            self.assertEqual(json.loads(run_cli(*prefix, "remove", "--index", "1"))["removed"], 1)

    def test_recommendation_emits_primary_and_backup_cards(self):
        rows = [{"name": f"Sample {i}", "url": f"https://tabelog.com/en/tokyo/A1301/A130101/{i:08d}/",
                 "id": f"{i:08d}", "rating": 3.8, "reviews": 550, "budget_lunch_low": 4000,
                 "area_genre": "Ginza / Sushi", "online_booking": True} for i in range(1, 7)]
        info = {"courses": [{"name": "Sample lunch", "meal": "lunch", "price_jpy": 4500}]}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(tabelog, "search", return_value={"results": rows}), \
                patch.object(tabelog.TabelogCatalog, "enrich_shortlist", return_value=info), \
                patch.object(tabelog.TabelogCatalog, "recommendation_photos", return_value={}), \
                patch.object(tabelog, "gallery", return_value={}), \
                patch.object(recommendation, "_availability_7d", return_value=[]), \
                patch.object(sys, "argv", [str(CLI), "recommend", "--area", "Ginza",
                                          "--budget", "5000", "--backup-limit", "5", "--out-dir", tmp]), \
                patch("builtins.print"):
            cli.main()
            summary = json.loads((Path(tmp) / "recommend-summary.json").read_text())
            self.assertEqual(summary["query"]["lang"], "en")
            self.assertEqual([x["rank"] for x in summary["restaurants"]], [1, 2, 3, 4, 5])
            self.assertEqual([x["rank"] for x in summary["more_restaurants"]], [6])
            self.assertEqual(summary["restaurants"][0]["plan_source"], "online_course")
            self.assertTrue((Path(tmp) / "recommend-card-6.html").exists())

    def test_watch_only_matches_selected_branch_and_exact_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = str(Path(tmp) / "watch.json")
            url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
            run_cli("waitlist", "--file", state, "add", "--name", "Sample", "--url", url,
                    "--date", "2027-01-15", "--time", "19:00", "--people", "2")
            rows = [{"name": "Sample", "id": "12345679", "available_times": ["19:00"]},
                    {"name": "Sample", "id": "12345678", "available_times": ["19:30"]}]
            for expected in (False, True):
                with patch.object(tabelog, "search", return_value={"results": rows}), \
                        patch.object(sys, "argv", [str(CLI), "waitlist", "--file", state, "check"]), \
                        patch("tabetai.providers.adapters.booking._get", side_effect=OSError), \
                        patch("builtins.print") as printed:
                    cli.main()
                payload = json.loads(printed.call_args.args[0])
                result = payload["results"][0]
                self.assertEqual(result["available"], expected)
                self.assertEqual(result["action"], "book_immediately_then_notify"
                                 if expected else "keep_watching")
                # State 9: waitlist consent is upfront auto-book authorization;
                # the note must never tell the agent to re-confirm first.
                self.assertIn("upfront waitlist authorization", payload["note"])
                self.assertIn("without re-confirming", payload["note"])
                self.assertNotIn("never booked automatically", payload["note"])
                rows[1]["available_times"] = ["19:00"]

    @patch.object(tabelog.TabelogCatalog, "availability_slots", return_value=[])
    def test_vacancy_matches_restaurant_by_id(self, _):
        from argparse import Namespace
        args = Namespace(name="Sample", url="https://tabelog.com/en/tokyo/A1301/A130101/12345678/",
                         id=None, area=None, date="2027-01-05", time="12:00", people=2, locale="en")
        with patch.object(tabelog, "search", return_value={"results": [{"id": "12345679"}]}):
            self.assertFalse(availability.vacancy(args, catalog=tabelog.create_catalog())["available"])
        with patch.object(tabelog, "search", return_value={"results": [{"id": "12345678", "available_times": ["12:00"]}]}):
            self.assertTrue(availability.vacancy(args, catalog=tabelog.create_catalog())["available"])


class ProviderBoundaryTest(unittest.TestCase):
    def test_five_card_mode_skips_backup_galleries_without_changing_ranking(self):
        from argparse import Namespace
        ranks = {}
        rows = [{"id": str(i), "url": f"https://example.invalid/{i}", "name": f"Sample {i}",
                 "rating": 3.9, "reviews": 550, "budget_lunch_low": 4000} for i in range(20)]
        for backups in (5, 0):
            catalog = self.fake()
            with tempfile.TemporaryDirectory() as tmp, patch.object(catalog, "search", return_value=rows):
                args = Namespace(area=None, keyword=None, genre=None, date=None,
                                 time=None, people=2, budget=5000, meal=None, limit=5,
                                 out_dir=tmp, locale="en", lang="en", backup_limit=backups)
                result = recommendation.recommend(args, catalog=catalog, render_card=_render_card, write_compare=_write_compare)
                ranks[backups] = [(r["name"], r["score"], r["plan"]) for r in result["restaurants"]]
                self.assertEqual(len(result["more_restaurants"]), backups)
                self.assertEqual(len(catalog.gallery_calls), 0)
                self.assertEqual(len(catalog.enrichment_calls), 10)
                self.assertEqual(len(list(Path(tmp).glob("recommend-card-*.html"))), 5 + backups)
        self.assertEqual(ranks[5], ranks[0])

    def test_hero_does_not_require_proxy_or_javascript(self):
        from argparse import Namespace
        from html.parser import HTMLParser
        images = []
        self_test = self
        class Images(HTMLParser):
            def handle_starttag(self, tag, attrs):
                self_test.assertNotEqual(tag, "img")
                if "background-image" in (dict(attrs).get("style") or ""):
                    images.append(dict(attrs))
        hero = "https://tblg.k-img.com/sample.jpg"
        args = Namespace(lang="en", date=None, time=None, people=2, budget=None, genre=None)
        html = _render_card(1, {"name": "Sample", "url": "https://example.invalid/"},
                            {"hero_photo_url": hero}, None, args, "")
        Images().feed(html)
        self.assertIn(f"url('{hero}')", images[0]["style"])
        self.assertNotIn("onerror", images[0])

    @staticmethod
    def fake():
        class ExampleCatalog:
            def __init__(self):
                self.queries = []
                self.gallery_calls = []
                self.enrichment_calls = []

            def search(self, query):
                self.queries.append(query)
                if query.keyword:
                    return [{"id": "2", "available_times": ["12:00"]}]
                return [] if query.vacancy_date else [
                    {"id": str(i), "url": f"https://example.invalid/{i}", "name": f"Sample {i}",
                     "rating": 3.8, "reviews": 550, "budget_lunch_low": 4000}
                    for i in range(2, 8)]

            def detail(self, url, locale):
                return {"name": "Sample 2"}

            def gallery(self, venue, locale, *, categories=(1, 3, 4)):
                self.gallery_calls.append(venue["id"])
                return {"food_photo_urls": ["https://tblg.k-img.com/gallery-sample.jpg"]}

            def enrich(self, venue, locale, *, include_gallery=True, meal=None, menu_mode="always"):
                self.enrichment_calls.append((venue["id"], include_gallery))
                return {"courses": [{"name": "Lunch", "meal": "lunch", "price_jpy": 4500}]}

        return ExampleCatalog()

    def test_fallback_only_runs_once_when_candidates_still_short(self):
        from tabetai.application.search.discovery import candidate_pool
        from tabetai.ports.catalog import SearchQuery
        catalog = self.fake()
        rows = candidate_pool(catalog, SearchQuery(vacancy_date="2027-01-05"), 10)
        self.assertEqual(len(rows), 6)
        self.assertEqual([q.vacancy_date for q in catalog.queries], ["2027-01-05", None])

    def test_recommend_uses_fake_provider_and_skips_backup_probes(self):
        from argparse import Namespace
        catalog = self.fake()
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(area=None, keyword=None, genre=None, date="2027-01-05",
                             time="12:00", people=2, budget=5000, meal=None, limit=1, backup_limit=5,
                             out_dir=tmp, locale="en", lang="en")
            with patch.object(tabelog, "search", side_effect=AssertionError("legacy search called")), \
                 patch.object(tabelog, "card", side_effect=AssertionError("legacy card called")):
                result = recommendation.recommend(args, catalog=catalog, render_card=_render_card, write_compare=_write_compare)
            self.assertEqual(len(result["more_restaurants"]), 5)
            # default availability preview is 2 days (target + next); 7-day
            # checks are on demand for a selected restaurant
            self.assertEqual(len(result["restaurants"][0]["availability_7d"]), 2)
            for row in result["more_restaurants"]:
                self.assertEqual(row["availability_7d"][0]["reason"], "not_checked")
            self.assertEqual(len([q for q in catalog.queries if q.keyword]), 2)
            # compare card deferred by default; pick still computed
            self.assertIsNone(result["compare_html"])
            self.assertTrue(result["compare_deferred"])
            self.assertIsNotNone(result["pick"])
            self.assertFalse((Path(tmp) / "compare-card.html").exists())

    def test_one_day_reuses_list_without_any_individual_probes(self):
        from argparse import Namespace
        counts = {}
        displayed = {}
        for days in (7, 1):
            catalog = self.fake()
            with tempfile.TemporaryDirectory() as tmp:
                args = Namespace(area=None, keyword=None, genre=None, date="2027-01-05",
                                 time="12:00", people=2, budget=5000, meal=None, limit=5,
                                 out_dir=tmp, locale="en", lang="en", availability_days=days)
                result = recommendation.recommend(args, catalog=catalog, render_card=_render_card, write_compare=_write_compare)
                displayed[days] = [(r["name"], r["score"], r["plan"])
                                   for r in result["restaurants"]]
                self.assertTrue(all(len(r["availability_7d"]) == days
                                    for r in result["restaurants"]))
                counts[days] = sum(q.keyword is not None for q in catalog.queries)
        self.assertEqual(counts, {7: 35, 1: 0})
        self.assertEqual(displayed[7], displayed[1])

    def test_gallery_deferred_by_default_and_opt_in_fetches_rendered_cards(self):
        from argparse import Namespace
        catalog = self.fake()
        rows = [{"id": str(i), "url": f"https://example.invalid/{i}", "name": f"Sample {i}",
                 "rating": 3.9, "reviews": 550, "budget_lunch_low": 4000} for i in range(20)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(catalog, "search", return_value=rows):
            args = Namespace(area=None, keyword=None, genre=None, date=None,
                             time=None, people=2, budget=5000, meal=None, limit=5, backup_limit=5,
                             out_dir=tmp, locale="en", lang="en")
            result = recommendation.recommend(args, catalog=catalog, render_card=_render_card, write_compare=_write_compare)
            emitted = result["restaurants"] + result["more_restaurants"]
            self.assertEqual(len(catalog.enrichment_calls), 10)
            self.assertFalse(any(include_gallery for _, include_gallery in catalog.enrichment_calls))
            # gallery deferred by default: zero gallery calls, hero photos
            # fill the strip, `gallery` command fetches on demand
            self.assertEqual(len(catalog.gallery_calls), 0)
            for row in emitted:
                self.assertEqual(row["gallery_status"], "deferred")
            # opt-in fetches one combined gallery per emitted card
            catalog2 = self.fake()
            with patch.object(catalog2, "search", return_value=rows):
                args2 = Namespace(area=None, keyword=None, genre=None, date=None,
                                  time=None, people=2, budget=5000, meal=None, limit=5,
                                  backup_limit=5, out_dir=tmp, locale="en", lang="en", with_gallery=True)
                result2 = recommendation.recommend(args2, catalog=catalog2, render_card=_render_card, write_compare=_write_compare)
            self.assertEqual(len(catalog2.gallery_calls), 10)
            for row in result2["restaurants"] + result2["more_restaurants"]:
                self.assertEqual(row["gallery_status"], "loaded")
                self.assertIn("gallery-sample.jpg", Path(row["card_html"]).read_text())

    def test_no_match_and_provider_error_are_not_sold_out(self):
        from tabetai.application.search.discovery import preview
        from tabetai.ports.catalog import SearchQuery
        catalog = self.fake()
        query = SearchQuery(vacancy_date="2027-01-05")
        venue = {"id": "missing", "name": "Sample"}
        row = preview(catalog, venue, query, 1)[0]
        self.assertEqual((row["status"], row["reason"]), ("unknown", "no_matching_result"))
        with patch.object(catalog, "search", side_effect=OSError("offline")):
            row = preview(catalog, venue, query, 1)[0]
        self.assertEqual((row["status"], row["reason"]), ("unknown", "provider_error"))

    def test_requested_slot_is_distinct_from_nearby_slots(self):
        from tabetai.application.search.discovery import classify_slot
        match = [{"id": "2", "available_times": ["12:30"]}]
        self.assertEqual(classify_slot(match, "12:00"), ("unknown", "nearby_slots_only"))
        self.assertEqual(classify_slot(match, "12:30"), ("available", None))

    def test_on_demand_preview_does_not_repeat_first_date(self):
        from argparse import Namespace
        catalog = self.fake()
        args = Namespace(name="Sample 2", url=None, id="2", area=None, date="2027-01-05",
                         time="12:00", people=2, locale="en", days=3)
        result = availability.vacancy(args, catalog=catalog)
        self.assertEqual([q.vacancy_date for q in catalog.queries],
                         ["2027-01-05", "2027-01-06", "2027-01-07"])
        self.assertTrue(result["available"])
        self.assertEqual(len(result["availability_7d"]), 3)
