"""The shortlist keeps full finalist evidence while bounding discovery work."""
from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.recommendation import recommend
from tabetai.application.recommendation.plan import plan_recommendation
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.adapters import tabelog


def course_html(number):
    return (f'<div class="rstdtl-course-list js-rstdtl-course-list">'
            f'<a href="https://tabelog.com/en/tokyo/A1301/A130101/12345678/party/{number}/">'
            f'<span class="rstdtl-course-list__course-title-text">Lunch course {number}</span></a>'
            f'<span data-real-price="{number},000"></span>'
            '<dl class="rstdtl-course-list__course-rule"><dd>1 - 6</dd></dl></div>')


def overview_review(number):
    return (f'<li class="rstdtl-top-rvwlst__list-item"><a class="rstdtl-rvw__title-target">Review {number}</a>'
            f'<p class="rstdtl-rvw__comment">Original excerpt {number}...<a>View details</a></p>'
            '<p class="c-rating-v3 c-rating-v3--val45"></p>'
            '<p class="rstdtl-rvw__dtl-date">Visited on December, 2026</p></li>')


class ShortlistTest(unittest.TestCase):
    def run_pipeline(self, *, sparse=False, prefer=None, filtered=False, dated=False, local=False, minimum=None):
        meal = "dinner" if dated else "lunch"

        class Catalog:
            def __init__(self):
                self.queries, self.short_calls, self.full_calls = [], [], []

            def search(self, query):
                self.queries.append(query)
                count = 3 if sparse and query.start_page == 1 else 20
                if local:
                    return [{"id": str(i), "name": f"Sample {i}", "url": f"https://example.invalid/{i}/",
                             "rating": 3.4 if i < 5 else 3.39, "reviews": 80 if i < 5 else 79,
                             "budget_lunch_low": 4000} for i in range(20)]
                if dated:
                    ids = range(5) if query.vacancy_date else range(7)
                    return [{"id": str(i), "name": f"Sample {i}", "url": f"https://example.invalid/{i}/",
                             "rating": 3.7 if i < 5 else 4.7 - i / 10, "reviews": 550,
                             "available_times": ["19:00"], "budget_lunch_low": 4000} for i in ids]
                if filtered and query.start_page == 1:
                    return [{"id": str(i % 19), "name": f"Sample {i}", "url": f"https://example.invalid/{i}/",
                             "rating": 4.0, "reviews": 500 if i < 4 or i == 19 else 1} for i in range(20)]
                return [{"id": str(i), "name": f"Sample {i}", "url": f"https://example.invalid/{i}/",
                         "rating": 4.0, "reviews": 500, "budget_lunch_low": 4000} for i in range(count)]

            def search_page(self, query):
                return self.search(query), query.start_page < 3

            def material(self):
                return {"courses": [{"name": f"vegetarian {meal.title()} course", "meal": meal, "price_jpy": 5000}],
                        "reviews_recent": [{"rating": 4.0, "excerpt": "Sample review"}] * 3,
                        "hero_photo_url": "https://tblg.k-img.com/0.jpg",
                        "hero_photo_urls": [f"https://tblg.k-img.com/{i}.jpg" for i in range(6)],
                        "_menus_deferred": True}

            def enrich_shortlist(self, row, locale, **kwargs):
                self.short_calls.append(row["id"])
                return self.material()

            def enrich_for_ranking(self, row, locale):
                self.full_calls.append(row["id"])
                return {**self.material(), "_menus_deferred": False}

            def menus(self, *args):
                raise AssertionError("unnecessary menu request")

            def gallery(self, *args):
                raise AssertionError("photos already present")

        catalog, prepared = Catalog(), []
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(area=None, keyword=None, genre=None, date=None, time=None, people=2,
                             budget=None, meal="lunch", limit=5, prefer=prefer,
                             backup_limit=0, availability_days=1, out_dir=tmp, locale="en", lang="en")
            if minimum:
                args.min_rating, args.min_reviews = minimum
            if dated:
                args.date, args.time, args.meal = "2027-01-15", "19:00", "dinner"
            result = recommend(args, catalog=catalog, render_card=_render_card,
                               write_compare=_write_compare, prepare_photos=prepared.append)
            expected = 0 if minimum else 5
            self.assertEqual(len(result["restaurants"]), expected)
            self.assertFalse(list(Path(tmp).glob("preview*")))
            self.assertEqual(len(list(Path(tmp).glob("recommend-card-*.html"))), expected)
            self.assertTrue(all(len(row["photo_urls"]) == 5 for row in result["restaurants"]))
            self.assertTrue(all(len(row["review_excerpts"]) == 3 for row in result["restaurants"]))
            return result, catalog, prepared

    def test_slot_matches_do_not_hide_standout_or_other_watch_candidates(self):
        result, catalog, _ = self.run_pipeline(dated=True)
        self.assertCountEqual([(q.vacancy_date, q.vacancy_time, q.people) for q in catalog.queries],
                              [("2027-01-15", "19:00", 2), (None, None, 2)])
        self.assertEqual(result["discovery"]["page_history"][0]["matching_slots"], 5)
        self.assertEqual([r["requested_slot"] for r in result["restaurants"]], ["available"] * 4 + ["unknown"])
        self.assertEqual(result["restaurants"][-1]["name"], "Sample 5")
        self.assertEqual([r["id"] for r in result["watch_candidates"]], ["5", "6"])
        self.assertTrue(all(not r["available_times"] for r in result["watch_candidates"]))

    def test_tolerance_fills_five_before_requesting_next_page(self):
        result, catalog, _ = self.run_pipeline(local=True)
        self.assertEqual(len(catalog.queries), 1)
        page = result["discovery"]["page_history"][0]
        self.assertEqual((page["eligible"], page["within_tolerance"]), (0, 5))
        self.assertEqual(page["stop_reason"], "within_tolerance")
        self.assertTrue(all(r["quality_band"] == "near_threshold" for r in result["restaurants"]))

    def test_explicit_floors_do_not_relax(self):
        result, catalog, _ = self.run_pipeline(local=True, minimum=(3.5, 100))
        self.assertEqual(len(catalog.queries), 3)
        self.assertFalse(result["threshold_relaxed"])

    def test_dated_and_unrestricted_pagination_end_independently(self):
        from tabetai.application.search.discovery import discover_pages
        from tabetai.ports.catalog import SearchQuery
        calls = []

        class Catalog:
            def search_page(self, query):
                calls.append((query.vacancy_date, query.start_page))
                return [], bool(query.vacancy_date and query.start_page == 1)

        plan = plan_recommendation(Namespace(limit=5, time=None, meal=None, budget=None), Catalog())
        _, history = discover_pages(Catalog(), SearchQuery(vacancy_date="2027-01-15"), plan, list)
        self.assertCountEqual(calls, [("2027-01-15", 1), (None, 1), ("2027-01-15", 2)])
        self.assertEqual(history[-1]["stop_reason"], "last_page")

    def test_next_link_is_independent_of_row_count(self):
        from tabetai.ports.catalog import SearchQuery
        for html, more in [('<a href="/2/" rel="next">Next</a>', True), ("<html></html>", False)]:
            with patch.object(tabelog, "fetch", return_value=html):
                self.assertEqual(tabelog.search(SearchQuery())["has_next"], more)

    def test_twenty_rows_need_one_page_and_only_five_full_finalists(self):
        result, catalog, prepared = self.run_pipeline()
        self.assertEqual([q.pages for q in catalog.queries], [1])
        self.assertEqual(catalog.queries[0].sort, "rating")
        self.assertEqual(len(catalog.short_calls), 5)
        self.assertEqual(catalog.full_calls, [])
        self.assertEqual(result["discovery"]["selection"], "list_rank_then_full_finalists")
        self.assertEqual(len(prepared), 10)  # early venue preparation + final deduped queue
        self.assertTrue(all(len(urls) == 5 for urls in prepared))

    def test_twenty_rows_with_only_four_unique_matches_fetch_next_page_once(self):
        result, catalog, _ = self.run_pipeline(filtered=True)
        self.assertEqual([(q.start_page, q.pages) for q in catalog.queries], [(1, 1), (2, 1)])
        history = result["discovery"]["page_history"]
        self.assertEqual([h["eligible"] for h in history], [4, 5])
        self.assertEqual(history[0]["received"], 20)
        self.assertFalse(result["threshold_relaxed"])

    def test_provider_fetches_only_requested_page(self):
        from tabetai.ports.catalog import SearchQuery
        with patch.object(tabelog, "fetch", return_value="") as fetch:
            tabelog.search(SearchQuery(area="Ginza", genre="sushi", start_page=2))
        self.assertEqual(fetch.call_count, 1)
        self.assertIn("PG=2", fetch.call_args.args[0])

    def test_discovery_adds_second_page_only_when_first_page_is_short(self):
        result, catalog, _ = self.run_pipeline(sparse=True)
        self.assertEqual([q.start_page for q in catalog.queries], [1, 2])
        self.assertEqual(result["discovery"]["search_pages_per_pass"], 2)

    def test_preference_requests_preserve_larger_candidate_evidence(self):
        result, catalog, _ = self.run_pipeline(prefer="vegetarian")
        self.assertEqual(catalog.short_calls, [])
        self.assertEqual(len(catalog.full_calls), 10)
        self.assertEqual(result["discovery"]["selection"], "enriched_candidate_rank")

    def test_text_only_courses_parse_and_complete_embedded_menu_skips_party_page(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        page = (f'<a href="{url}party/">Set menu</a>' + course_html(2) + course_html(3)
                + f'<a href="{url}party/">View more set menu（2）</a>')
        calls = []

        def fetch(target, locale):
            calls.append(target)
            return page if target == url else ""

        with patch.object(tabelog, "fetch", side_effect=fetch):
            info = tabelog.create_catalog().enrich_shortlist({"url": url}, "en")
        self.assertEqual(len(info["courses"]), 2)
        self.assertEqual(info["courses"][0]["price_jpy"], 2000)
        self.assertEqual(info["courses"][0]["meal"], "lunch")
        self.assertEqual(info["course_count"], 2)
        self.assertEqual(set(calls), {url, url + "dtlrvwlst/"})

    def test_partial_embedded_courses_fetch_full_list_before_ranking(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        page = course_html(3) + f'<a href="{url}party/">View more set menu（2）</a>'
        with patch.object(tabelog, "fetch", side_effect=lambda target, locale:
                          page if target == url else course_html(2) + course_html(3) if target.endswith("party/") else "") as fetch:
            info = tabelog.create_catalog().enrich_shortlist({"url": url}, "en")
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(len(info["courses"]), 2)
        self.assertEqual(info["data_sources"]["courses"], "course_list")

    def test_explicit_zero_counts_skip_empty_course_and_menu_pages(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        page = '<ol class="rstdtl-navi__sublist party-menu">' + "".join(
            '<li class="rstdtl-navi__sublist-item"><div class="rstdtl-navi__sub-nolink">'
            f'<span class="rstdtl-navi__sublist-item-genre">{label}'
            '<span class="rstdtl-navi__sublist-item-count">(<em>0</em>)</span></span></div></li>'
            for label in ("Set menu", "Food", "Lunch")) + '</ol>'
        with patch.object(tabelog, "fetch", side_effect=lambda target, locale: page if target == url else "") as fetch:
            catalog = tabelog.create_catalog()
            info = catalog.enrich_shortlist({"url": url}, "en")
            material = catalog.menus({"url": url}, "en", info)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(info["menu_counts"], {"courses": 0, "food": 0, "lunch": 0})
        self.assertEqual(material["menu_status"], "loaded")
        self.assertEqual(material["menu"], [])
        self.assertEqual(tabelog.parse_menu_counts('<nav>no counters</nav>'), {})

    def test_photo_preparation_starts_before_course_completion(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        photo = "https://tblg.k-img.com/restaurant/images/Rvw/1/640x640_rect_aaaaaaaaaaaaaaaa.jpg"
        page = (course_html(3) + f'<img class="p-main-photos__slider-image" src="{photo}">'
                + f'<a href="{url}party/">View more set menu（2）</a>')
        prepared = []

        def fetch(target, locale):
            if target.endswith("party/"):
                self.assertEqual(prepared, [[photo]])
                return course_html(2) + course_html(3)
            return page if target == url else ""

        with patch.object(tabelog, "fetch", side_effect=fetch):
            info = tabelog.create_catalog().enrich_shortlist({"url": url}, "en", on_photos=prepared.append)
        self.assertEqual(len(info["courses"]), 2)

    def test_three_rated_overview_samples_avoid_extra_review_list(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        page = (course_html(2) + f'<a href="{url}party/">View more set menu（1）</a>'
                + ''.join(overview_review(i) for i in range(3)))
        with patch.object(tabelog, "fetch", return_value=page) as fetch:
            info = tabelog.create_catalog().enrich_shortlist({"url": url}, "en")
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(info["data_sources"]["reviews"], "overview_sample")
        self.assertEqual(len(info["reviews_recent"]), 3)
        self.assertEqual(info["reviews_recent"][0]["rating"], 4.5)
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "Original excerpt 0...")

    def test_insufficient_overview_samples_fetch_review_list(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        page = course_html(2) + f'<a href="{url}party/">View more set menu（1）</a>' + overview_review(1)
        with patch.object(tabelog, "fetch", return_value=page) as fetch:
            info = tabelog.create_catalog().enrich_shortlist({"url": url}, "en")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(info["data_sources"]["reviews"], "review_list")

    def test_exhausted_review_count_skips_review_list(self):
        url = "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"
        page = course_html(2) + f'<a href="{url}party/">View more set menu（1）</a>' + overview_review(1)
        with patch.object(tabelog, "fetch", return_value=page) as fetch:
            info = tabelog.create_catalog().enrich_shortlist({"url": url, "reviews": 1}, "en")
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(info["data_sources"]["reviews"], "overview_sample")
        self.assertEqual(len(info["reviews_recent"]), 1)


class PlanningTest(unittest.TestCase):
    def test_dinner_discovery_uses_dinner_budget(self):
        args = Namespace(meal=None, time="19:00", budget=3000, limit=5)
        plan = plan_recommendation(args, tabelog.create_catalog())
        dear, near, fits = ({"budget_lunch_low": lunch, "budget_dinner": dinner}
                            for lunch, dinner in ((1000, "JPY 9,000"), (10000, "JPY 4,000"), (10000, "JPY 2,000")))
        self.assertEqual([plan.budget_rank(row) for row in (dear, near, fits)], [3, 1, 0])
        self.assertEqual([plan.price_tier(row) for row in (dear, near, fits)], [0, 0, 0])  # the assistant chooses, or no budget

    def test_fallback_changes_evidence_without_adding_backup_cards(self):
        args = Namespace(meal=None, time=None, budget=None, limit=5, prefer="vegetarian")
        plan = plan_recommendation(args, tabelog.create_catalog())
        self.assertFalse(plan.shortlist)
        self.assertEqual((plan.output_count, plan.candidate_count), (5, 10))
