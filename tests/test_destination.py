"""A place abroad is answered at once, and nothing is asked of a platform that covers Japan only."""
import contextlib
import io
import json
from unittest import TestCase
from unittest.mock import patch

from tabetai import cli, entry
from tabetai.domain.destination import destination
from tabetai.providers import registry
from tabetai.providers.geography.places import PLACES
from tabetai.providers.geography.tabelog_areas import AREA_NAMES
from tabetai.providers.markets import market_of, require_market


class DestinationTest(TestCase):
    def test_places_abroad_in_several_languages(self):
        for country, names in {"US": ("New York", "East Village, New York, NY", "紐約東村", "ニューヨーク", "뉴욕", "LA", "洛杉磯"),
                               "TW": ("台北 大安區", "Taiwan"), "KR": ("Seoul", "ソウル", "首爾"), "GB": ("Soho London",)}.items():
            for name in names:
                self.assertEqual(market_of(name), country, name)

    def test_japanese_places_stay_in_japan(self):
        for name in ("銀座", "Ginza", "Little Korea", "Chinatown Yokohama", "仁川", "高雄", "江南", "大田", "中国地方", "ラ・パリ", "無名駅", "", None):
            self.assertEqual(market_of(name), "JP", name)
        known = {*PLACES, *(name for group in AREA_NAMES.values() for name in group)}
        self.assertEqual([name for name in known if destination(name)], [])

    def test_a_given_country_decides(self):
        self.assertEqual(market_of("Springfield", "US"), "US")
        self.assertEqual(market_of("Paris", "JP"), "JP")

    def test_only_a_worldwide_platform_named_for_a_search_goes_abroad(self):
        self.assertEqual(require_market("New York", command="search", provider="google_maps"), "US")
        for command, provider in (("search", "tabelog"), ("search", "opentable"), ("recommend", "google_maps"), ("recommend", None)):
            with self.assertRaises(ValueError) as refused:
                require_market("New York", command=command, provider=provider)
            self.assertEqual(refused.exception.payload["reason"], "unsupported_destination")


class NothingIsAskedTest(TestCase):
    def answer(self, *argv):
        out = io.StringIO()
        with patch.object(registry.Provider, "catalog", side_effect=AssertionError("asked a platform")), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(list(argv))
        return json.loads(out.getvalue())

    def test_the_commands_say_that_it_is_not_covered(self):
        for argv in (("search", "--area", "New York", "--genre", "sushi"), ("search", "--area", "Taipei", "--name", "Sample"),
                     ("recommend", "--area", "New York", "--out-dir", "unused"), ("prewarm", "--area", "Seoul"),
                     ("search", "--area", "Springfield", "--market", "us")):
            answer = self.answer(*argv)
            self.assertEqual(answer["reason"], "unsupported_destination", argv)
            self.assertIn("do not say that nothing was found", answer["next_step"])

    def test_no_connection_is_opened_and_no_background_run_starts(self):
        with patch("tabetai.providers.transport.http.client.warm") as warm, \
             patch("tabetai.application.host.host_exchange.detach") as detach:
            self.assertFalse(entry.warm(["recommend", "--area", "New York", "--also", "all"]))
            for argv in (["recommend", "--detach", "--muse-assist", "auto", "--area", "New York"], ["prewarm", "--area", "New York"]):
                with self.assertRaises(ValueError):
                    entry._handoff(argv)
        warm.assert_not_called()
        detach.assert_not_called()
