from threading import Event
from unittest import TestCase
from types import SimpleNamespace

from tabetai.application.integration.combined import OtherSources
from tabetai.ports.catalog import SearchQuery


class ScopeTests(TestCase):
    def test_failure_on_page_two_is_partial_even_after_five(self):
        done = Event()
        def page(query, n):
            if n == 2:
                done.set()
                raise OSError()
            return [{"url": str(i), "name": str(i)} for i in range(5)], 2
        sources = OtherSources({"x": SimpleNamespace(listing_page=page)}, SearchQuery(),
                               page_gap=0, states={"y": "paused", "z": "not_connected"})
        self.assertTrue(done.wait(1))
        sources.wait_pages(1)
        result = sources.freeze()
        self.assertEqual((result["eligible"], result["current"], result["usable"]), (2, 0, 1))
        self.assertEqual(result["slots"]["x"]["state"], "partial")
        self.assertEqual(result["slots"]["x"]["pages"][-1]["state"], "failed")
        self.assertEqual(result["exclusions"], {"z": "not_connected"})

    def test_late_and_empty_are_different_and_choice_is_stable(self):
        release = Event()
        self.addCleanup(release.set)
        sources = OtherSources({"fast": SimpleNamespace(listing=lambda q: []),
                                "slow": SimpleNamespace(listing=lambda q: release.wait(2) and [])}, SearchQuery())
        sources.arrived(.1)
        self.assertEqual(sources.freeze()["current"], 1)
        release.set()
        sources.arrived(1)
        self.assertEqual(sources.freeze()["slots"]["slow"]["state"], "late")
        self.assertEqual(sources.freeze()["slots"]["fast"]["state"], "empty")

    def test_dish_failure_and_detail_refusal_are_independent(self):
        def fail(query):
            raise OSError()
        sources = OtherSources({"x": SimpleNamespace(listing=lambda q: [], dish_listing=fail)},
                               SearchQuery(dish=("ramen",)))
        sources.arrived(1)
        error = ValueError()
        error.code = 403
        sources.note("x", error)
        slot = sources.freeze()["slots"]["x"]
        self.assertEqual((slot["state"], slot["dish"], slot["detail"]), ("partial", "failed", "refused"))

    def test_cap_and_cancellation(self):
        calls = []
        def read(query, n):
            calls.append(n)
            return [{"name":"demo", "url":str(n)}], 20
        sources = OtherSources({"x": SimpleNamespace(listing_page=read)}, SearchQuery(), page_cap=1)
        sources.arrived(1)
        self.assertTrue(sources.freeze()["slots"]["x"]["truncated"])
        self.assertEqual(calls, [1])
        cancelled = Event()
        cancelled.set()
        sources = OtherSources({"x": SimpleNamespace(listing_page=read)}, SearchQuery(), cancel=cancelled)
        sources.wait_pages(1)
        self.assertEqual(sources.freeze()["slots"]["x"]["state"], "cancelled")
        self.assertEqual(calls, [1])

    def test_explicit_name_stays_on_one_provider(self):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch
        from tabetai import cli
        with patch("tabetai.providers.venue_index.lookup", side_effect=AssertionError()), \
             patch("tabetai.providers.registry.beside", side_effect=AssertionError()), \
             patch("tabetai.application.search.by_name.find", return_value={}) as find, redirect_stdout(io.StringIO()):
            cli.main(["search", "--area", "銀座", "--name", "Demo", "--provider", "tabelog"])
        self.assertEqual(list(find.call_args.args[2]), ["tabelog"])

    def test_city_and_locale_exclusions_before_health(self):
        from dataclasses import replace
        from unittest.mock import patch
        from tabetai.providers import registry
        profile = replace(registry.resolve("ikyu").profile, discovery_cities=(("JP","Tokyo"),),
                          discovery_locales=("en",))
        with patch.dict(registry._PROVIDERS, {"ikyu": registry.Provider(profile)}, clear=True), \
             patch.object(registry, "Cooldown", side_effect=AssertionError()):
            for city, locale, expected in (("Osaka","en","unsupported_city"), ("Tokyo","kr","unsupported_locale")):
                catalogs, states = registry.beside("tabelog", city=city, locale=locale)
                report = OtherSources(catalogs, SearchQuery(), states=states).freeze()
                self.assertEqual(report["exclusions"], {"ikyu":expected})
                self.assertIsNone(report["current"])

    def test_primary_failed_subquery_prevents_complete_coverage(self):
        sources = OtherSources({}, SearchQuery(), primary="demo")
        sources.primary_result("demo", [{"failed_lists":["slots"], "unique":5}], None, 1)
        self.assertEqual(sources.freeze()["slots"]["demo"]["state"], "partial")

    def test_missing_host_kept_in_denominator(self):
        from unittest.mock import patch
        from tabetai.providers import registry
        from tabetai.providers.markets import Route
        with patch.object(registry, "route", return_value=Route(host=("host_only",))):
            catalogs, states = registry.beside("google_maps", market="US")
        report = OtherSources(catalogs, SearchQuery(market="US"), states=states).freeze()
        self.assertEqual(report["slots"]["host_only"]["state"], "unavailable")
        self.assertEqual(report["eligible"], 1)

    def test_wrong_market_and_malformed_rows_are_not_empty(self):
        for row in ({"name":"Demo","url":"x","market":"US"}, {"name":"Demo"}):
            sources = OtherSources({"x":SimpleNamespace(listing=lambda q: [row])}, SearchQuery())
            sources.wait_pages(1)
            self.assertEqual(sources.freeze()["slots"]["x"]["state"], "failed")
            self.assertFalse(sources.new_places([]))
