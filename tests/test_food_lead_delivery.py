"""Separate native lead output is not a restaurant, a slot or a booking selection."""
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.host.host_exchange import brief_delivery
from tabetai.commands.recommendation import _delivery
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.food_leads import publish_leads


class FoodLeadDeliveryTests(TestCase):
    def test_publication_and_brief_host_delivery_in_six_languages(self):
        specialty = {"name": "Spring <Kitchen>", "url": "https://ifoodie.tw/restaurant/abc",
                     "printed_title": "芒果冰 & 草莓", "source_provider": "ifoodie",
                     "basis": "same_branch_public_named_specialty", "requires_restaurant_confirmation": True}
        general = {"name": "General Cafe", "url": "https://tabelog.com/fixture",
                   "provider": "tabelog", "kind": "general_context_alternative",
                   "context_status": "unverified", "requires_restaurant_confirmation": True}
        with TemporaryDirectory() as directory:
            for lang in ("en", "ja", "ko", "zh-TW", "zh-CN", "es"):
                with self.subTest(lang=lang):
                    args = Namespace(lang=lang, date=None, time=None, limit=5, out_dir=directory)
                    payload = {"restaurants": [], "more_restaurants": [], "expected": 0,
                               "delivery_metrics": {}, "summary_json": str(Path(directory) / "summary.json"),
                               "translation": {"lint_warnings": []}, "timings_s": {}, "media": {"cards": []},
                               "discovery": {"enriched_candidates": 2}, "named_food_advisories": [specialty],
                               "context_alternatives": [general], "pick": None, "compare_html": None}
                    payload.update(publish_leads(args, payload))
                    with (patch("tabetai.commands.recommendation._report_stats"),
                          patch("tabetai.commands.recommendation._offer_update")):
                        delivered = brief_delivery(_delivery(args, payload, object(), None, {}, monotonic()))
                    self.assertIsNone(delivered["pick"])
                    self.assertIsNone(delivered["comparison"])
                    self.assertEqual(delivered["cards"], [])
                    self.assertEqual(delivered["restaurants"], [])
                    self.assertEqual(delivered["options"], [_t(args, "opt_again")])
                    self.assertEqual(delivered["named_food_advisories"], [specialty])
                    self.assertEqual(delivered["context_alternatives"], [general])
                    self.assertEqual(delivered["food_leads_label"], _t(args, "food_lead_title"))
                    html = Path(delivered["food_leads_html"]).read_text("utf-8")
                    self.assertIn(f'<html lang="{lang}">', html)
                    self.assertIn("Spring &lt;Kitchen&gt;", html)
                    self.assertIn("芒果冰 &amp; 草莓", html)
                    self.assertNotIn("<script", html)
                    self.assertNotIn('href=', html)
                    for slug in ("specialty", "specialty_note", "general", "general_note"):
                        self.assertIn(_t(args, "food_lead_" + slug), html)
                    self.assertLess(html.index("Spring &lt;Kitchen&gt;"), html.index("General Cafe"))

    def test_verified_branch_with_localized_slug_and_linked_partner_take_precedence(self):
        from tabetai.application.recommendation.lead_groups import separate_delivered
        canonical = "https://ifoodie.tw/restaurant/" + "a"*24
        source = {"url": canonical, "name": "Example"}
        # Same name alone cannot erase a different branch.
        distinct = {"url": "https://ifoodie.tw/restaurant/" + "b"*24, "name": "Example"}
        linked = {"url": "https://tabelog.com/visited/", "name": "Linked example"}
        summary = {"restaurants": [{**source, "url": canonical+"-Local-name", "also_on": [linked]}],
                   "more_restaurants": [], "named_food_advisories": [source, distinct],
                   "context_alternatives": [source, distinct, linked]}
        separate_delivered(summary)
        self.assertEqual(summary["named_food_advisories"], [distinct])
        self.assertEqual(summary["context_alternatives"], [])

    def test_empty_or_ordinary_run_adds_no_widget_or_file(self):
        with TemporaryDirectory() as directory:
            args = Namespace(lang="en", out_dir=directory)
            for summary in ({}, {"context_alternatives": [], "named_food_advisories": []}):
                self.assertEqual(publish_leads(args, summary), {})
            self.assertEqual(list(Path(directory).iterdir()), [])
