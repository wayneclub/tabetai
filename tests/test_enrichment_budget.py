"""Ranking-equivalent enrichment and reuse of already fetched photos."""
from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.recommendation import recommend
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.presentation.muse.compare import _write_compare
from tabetai.providers.adapters import tabelog


class EnrichmentBudgetTest(unittest.TestCase):
    def run_pipeline(self, phased, **options):
        class Catalog:
            def __init__(self):
                self.menu_calls = []
                self.gallery_calls = []

            def search(self, query):
                return [{"id": str(i), "name": f"Sample {i}", "url": f"https://example.invalid/{i}/",
                         "rating": 3.9, "reviews": 550, "budget_lunch_low": 4000}
                        for i in range(20)]

            def menus(self, row, locale, info):
                self.menu_calls.append(row["id"])
                return {"lunch_menu": [{"name": "Lunch set", "price_jpy": 3000}],
                        "menu": [{"name": "beef vegetarian 食べ放題", "price_jpy": 3000}],
                        "_menus_deferred": False}

            def enrich_for_ranking(self, row, locale):
                return {"courses": [] if options.get("no_courses") else [
                            {"name": "Lunch course", "meal": "lunch", "price_jpy": 4500}],
                        "hero_photo_url": "https://tblg.k-img.com/hero.jpg",
                        "hero_photo_urls": [f"https://tblg.k-img.com/{i}.jpg" for i in range(6)],
                        "reviews_recent": [{"rating": 4.5}], "_menus_deferred": True}

            def enrich(self, row, locale, **kwargs):
                return {**Catalog.enrich_for_ranking(self, row, locale), **self.menus(row, locale, {})}

            def gallery(self, row, locale):
                self.gallery_calls.append(row["id"])
                return {}

        catalog = Catalog()
        if not phased:
            catalog.enrich_for_ranking = None
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(area=None, keyword=None, genre=None, date=None, time=None,
                             people=2, budget=5000, meal="lunch", limit=5, backup_limit=0,
                             out_dir=tmp, locale="en", lang="en", **{k: v for k, v in options.items() if k != "no_courses"})
            result = recommend(args, catalog=catalog, render_card=_render_card, write_compare=_write_compare)
            for row in result["restaurants"]:
                self.assertEqual(len(row["photo_urls"]), 5)
                self.assertTrue(row["lunch_menu"])
            return result, catalog

    def test_common_query_loads_menus_only_for_five_winners(self):
        full, old = self.run_pipeline(False)
        fast, new = self.run_pipeline(True)
        fields = ("name", "score", "plan", "score_breakdown", "ayce", "lunch_menu")
        self.assertEqual([[r[f] for f in fields] for r in full["restaurants"]],
                         [[r[f] for f in fields] for r in fast["restaurants"]])
        self.assertEqual(len(old.menu_calls), 10)
        self.assertEqual(len(new.menu_calls), 5)
        self.assertEqual(new.gallery_calls, [])

    def test_menu_dependent_requests_still_enrich_all_candidates(self):
        for options in ({"prefer": "vegetarian"}, {"avoid": "beef"}, {"no_raw": True},
                        {"ayce": "exclude"}, {"no_courses": True}):
            with self.subTest(options=options):
                full, old = self.run_pipeline(False, **options)
                fast, new = self.run_pipeline(True, **options)
                self.assertGreaterEqual(len(new.menu_calls), 10)
                self.assertEqual(sorted(new.menu_calls), sorted(old.menu_calls))
                self.assertEqual([(r["name"], r["score"]) for r in full["restaurants"]],
                                 [(r["name"], r["score"]) for r in fast["restaurants"]])

    def test_embedded_photos_preserve_real_sizes_and_decode_escaped_urls(self):
        low = "https://tblg.k-img.com/restaurant/images/Rvw/1/150x150_square_aaaaaaaaaaaaaaaa.jpg"
        high = low.replace("150x150_square", "640x640_rect")
        second = high.replace("aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb")
        page = f'<img data-src="{low}"><script>{{"images":["{high.replace(chr(47), chr(92) + chr(47))}","{second}"]}}</script>'
        self.assertEqual(tabelog.parse_photos(page, 8), [high, second])

    def test_shortlist_photo_fallback_reads_one_mixed_gallery_page(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        catalog = tabelog.create_catalog()
        with patch.object(tabelog, "fetch", return_value='<img data-src="https://tblg.k-img.com/restaurant/images/Rvw/1/640x640_rect_aaaaaaaaaaaaaaaa.jpg">') as fetch:
            photos = catalog.recommendation_photos({"url": url}, "en")
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(fetch.call_args.args[0], url + "dtlphotolst/")
        self.assertEqual(len(photos["additional_photo_urls"]), 1)

    def test_ranking_material_reads_three_pages_and_menus_are_separate(self):
        from tabetai.ports.catalog import SearchQuery
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        catalog = tabelog.create_catalog()
        with patch.object(tabelog, "fetch", return_value="") as fetch:
            info = catalog.enrich_for_ranking({"url": url}, "en")
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual({c.args[0] for c in fetch.call_args_list},
                             {url, url + "party/", url + "dtlrvwlst/"})
            self.assertTrue(info["_menus_deferred"])
            catalog.menus({"url": url}, "en", info)
            self.assertEqual(fetch.call_count, 5)
        filters = catalog.discovery_filters(SearchQuery(area="Ginza", genre="sushi", keyword="counter"))
        self.assertEqual(filters, {"area_path": "tokyo/A1301/A130101",
                                   "parameters": {"genre_name": "sushi", "sw": "counter"}})
