"""Destination resolution must precede every provider and background operation."""
import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli, entry
from tabetai.commands.arguments import parse_args
from tabetai.providers import markets
from tabetai.application.host.host_exchange import next_cards


class DestinationTests(TestCase):
    def test_ten_markets(self):
        for area, code, zone, currency in (
            ("銀座", "JP", "Asia/Tokyo", "JPY"), ("New York", "US", "America/New_York", "USD"),
            ("Taipei", "TW", "Asia/Taipei", "TWD"), ("서울", "KR", "Asia/Seoul", "KRW"),
            ("London", "GB", "Europe/London", "GBP"), ("Sydney", "AU", "Australia/Sydney", "AUD"),
            ("Paris", "FR", "Europe/Paris", "EUR"), ("Hong Kong", "HK", "Asia/Hong_Kong", "HKD"),
            ("Jurong", "SG", "Asia/Singapore", "SGD"), ("Bangkok", "TH", "Asia/Bangkok", "THB"),
        ):
            with self.subTest(area=area):
                ctx = markets.resolve_destination(area)
                self.assertEqual((ctx["market"], ctx["timezone"], ctx["currency"]), (code, zone, currency))
                self.assertEqual(ctx["area"], area)

    def test_a_lone_keyword_abroad_is_the_food(self):
        for area, market, word, genre in (("Jakarta", "ID", "nasi goreng", "nasi goreng"), ("London", "GB", "英國菜", "british")):
            args = parse_args(["recommend", "--area", area, "--market", market, "--keyword", word, "--muse-assist", "x", "--lang", "zh-TW"])
            self.assertEqual((args.genre, args.keyword), (genre, None))
        args = parse_args(["recommend", "--area", "London", "--market", "GB", "--keyword", "英國菜"])
        self.assertEqual(args.keyword, "英國菜")

    def test_subdivision_and_city(self):
        for area, market, region, zone in (
            ("Paris, Texas", "US", "TX", "America/Chicago"),
            ("London, Ontario", "CA", "ON", "America/Toronto"),
            ("Portland, ME", "US", "ME", "America/New_York"),
            ("Portland, Oregon", "US", "OR", "America/Los_Angeles"),
            ("Perth", "AU", "WA", "Australia/Perth"),
            ("Brisbane", "AU", "QLD", "Australia/Brisbane"),
        ):
            ctx = markets.resolve_destination(area)
            self.assertEqual((ctx["market"], ctx["subdivision"], ctx["timezone"]), (market, region, zone))
            self.assertTrue(ctx["city"])

    def test_invalid_routes_open_nothing(self):
        with patch("tabetai.providers.transport.http.client.warm") as jp, \
                patch("tabetai.providers.transport.keepalive.warm_provider") as abroad:
            for area, market in (("Portland", None), ("Springfield", "US"), ("XYZ-unknown", None),
                                 ("Sydney", "US"), ("New York", "JP"), ("銀座", "US"),
                                 ("Tokyo", "ZZ"), ("Paris, Texas", "FR"), ("Sydney, USA", None)):
                args = ["--area", area] + (["--market", market] if market else [])
                for cmd in ("prewarm", "search", "recommend", "vacancy"):
                    self.assertIsNone(entry.warm([cmd, *args]), (cmd, args))
                with self.assertRaises(ValueError):
                    entry._handoff(["prewarm", *args])
                with self.assertRaises(ValueError):
                    entry._handoff(["recommend", "--muse-assist", "auto", "--detach", *args])
            jp.assert_not_called()
            abroad.assert_not_called()

    def test_bad_name_query_never_hits_index(self):
        with patch("tabetai.providers.venue_index.lookup", side_effect=AssertionError()) as blocked, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["search", "--area", "XYZ-unknown", "--name", "Example"])
        blocked.assert_not_called()

    def test_gap_and_fold(self):
        for day, clock in (("2030-03-10", "02:30"), ("2030-11-03", "01:30")):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args(["recommend", "--area", "Los Angeles", "--date", day, "--time", clock])

    def test_next_rejects_different_city(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "next").mkdir()
            for folder, city in ((root, "Sydney"), (root / "next", "Perth")):
                (folder / "delivery.json").write_text(json.dumps({"more": 5, "destination": {"city": city}}))
            with self.assertRaises(ValueError):
                next_cards(root)

    def test_a_fold_can_be_identified_by_offset(self):
        for offset, expected in (("-07:00", "08:30"), ("-08:00", "09:30")):
            args = parse_args(["recommend", "--area", "Los Angeles", "--date", "2030-11-03",
                               "--time", "01:30", "--utc-offset=" + offset])
            self.assertEqual(args.visit_utc, "2030-11-03T" + expected + ":00+00:00")

    def test_city_names_cannot_escape_their_country(self):
        for area in ("Tokyo, US", "London, US", "New York, Japan", "Sydney, New York"):
            with self.subTest(area=area), self.assertRaises(ValueError):
                markets.choose(area)
        self.assertEqual(markets.choose("Paris, TX, USA")[0], "US")
        self.assertEqual(markets.resolve_destination("墨爾本")["timezone"], "Australia/Melbourne")
        self.assertEqual(markets.resolve_destination("臺北")["city"], "Taipei")

    def test_prewarm_and_direct_search_carry_the_same_destination(self):
        area = "New Taipei City"
        prewarm = entry._handoff(["prewarm", "--area", area])()
        with patch("tabetai.providers.adapters.inline.client.search", return_value={"result": []}) as search, \
                redirect_stdout(io.StringIO()) as output:
            cli.main(["search", "--area", area, "--provider", "inline", "--keyword", "demo"])
        self.assertEqual(search.call_args.kwargs["cities"], "newTaipeiCity")
        self.assertEqual(json.loads(output.getvalue())["destination"], prewarm["destination"])

    def test_skip_lists_use_the_saved_destination(self):
        from tabetai.application.host.host_exchange import shown_before
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            query = {"destination": markets.resolve_destination("New York")}
            summary = root / "summary.json"
            summary.write_text(json.dumps({"query":query, "restaurants":[]}))
            (root / "delivery.json").write_text(json.dumps({"summary":str(summary)}))
            self.assertEqual(shown_before([root], query["destination"]), [])
            with self.assertRaises(ValueError):
                shown_before([root], markets.resolve_destination("Los Angeles"))

    def test_search_budgets_use_destination_currency_and_reject_inverted_ranges(self):
        args = parse_args(["search", "--area", "New York", "--budget-min", "25", "--budget-max", "50"])
        self.assertEqual((args.resolved_market, args.budget_min, args.budget_max), ("US", 25, 50))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["search", "--area", "New York", "--budget-min", "50", "--budget-max", "25"])

    def test_dated_unknown_zone_does_not_contact_a_catalog(self):
        with patch("tabetai.providers.registry.Provider.catalog", side_effect=AssertionError()) as blocked, \
                redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["search", "--market", "US", "--area", "Example City",
                      "--vacancy-date", "2030-01-01", "--vacancy-time", "19:00"])
        blocked.assert_not_called()
