"""Budget audit contracts. Synthetic listings have no restaurant identifiers."""
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.budget_probe import probe
from tools.budget_trials import band_record, compare, local_bounds, status


def row(key, high=None):
    return dict(key=key, kind="upper" if high else "missing", low=None, high=high,
                label="", category=key, rating=4, reviews=35)


def sample(count):
    return dict(market="SG", currency="SGD", ceiling=25, base_ms=200,
                costs={"widen": 1, "widen_detail": 1},
                batches=[dict(source="google_maps", extra=stage, rows=rows, status="ok", ms=100)
                         for stage, rows in [(False, [row(i, 20) for i in range(count)]),
                                             ("widen", [row(0), row(10)]), ("widen_detail", [row(10, 22)])]])


class BudgetTrials(TestCase):
    def test_no_budget_skips_all_experimental_work(self):
        self.assertEqual(list(compare({})), [])
        with self.assertRaises(ValueError):
            probe("SG", "Singapore", None)

    def test_ordinal_is_not_cash(self):
        for provider in ("chope", "grab_dineout", "tripadvisor", "eatigo"):
            self.assertEqual(local_bounds("SG", provider, dict(row(1), label="$$$$", kind="ordinal")),
                             ("ordinal", None, None))

    def test_market_specific_labels(self):
        for market, text, bounds in [("VN", "₫700–800K", (700000, 800000)), ("PH", "₱1–500", (1, 500)),
                                     ("AG", "EC$20–40", (20, 40)), ("SG", "₫700–800K", (None, None))]:
            self.assertEqual(local_bounds(market, "google_maps", dict(row(1), label=text))[1:], bounds)
        self.assertEqual(local_bounds("TH", "wongnai", dict(row(1), label="ต่ำกว่า 100 บาท"))[2], 100)
        self.assertEqual(local_bounds("CA", "opentable", dict(row(1), label="≤CAN$30"))[2], 30)

    def test_foreign_and_ambiguous_bands_cannot_prove_fit(self):
        for market, sign, text in [("AZ", "$", "$30 and under"), ("CH", "€", "€30 and under")]:
            self.assertIsNone(band_record(market, 2, sign, text, 1)["high"])
        self.assertEqual(band_record("SG", 2, "S$", "$40 and under", 1)["high"], 40)
        self.assertEqual(status(20, 40, 25), "unknown")
        self.assertEqual(status(None, 25, 25), "within")
        self.assertEqual(status(30, None, 25), "over")

    def test_shadows_charge_only_triggered_reads_and_do_not_double_count(self):
        for result in compare(sample(5)):
            self.assertEqual((result["extra_ms"], result["http"], result["added"]), (0, 0, 0))
        listing, detail, *_ = compare(sample(4))
        self.assertEqual((listing["added"], listing["extra_rows"]), (0, 1))
        self.assertEqual((detail["added"], detail["http"], detail["extra_ms"]), (1, 2, 200))
