import json
import random
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.host.media import embed_images
from tabetai.domain.discovery_rank import variation
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import inline, opentable


def trial(rows, mode="bounded", **kwargs):
    return variation(rows, lambda x: x, lambda x: x["score"], lambda x: x["tier"], 5, mode=mode, **kwargs)[:5]


def slate(seed):
    rng = random.Random(seed)
    return [dict(name=f"shop{i}", branch_id=str(i), score=90 - i * rng.uniform(.25, .55), tier=0,
                 style="grill" if i < 5 else ["seafood","soup","deli"][i % 3],
                 reputation={"source":rng.choice(["a","b"])}) for i in range(12)]


class VariationTests(TestCase):
    def test_best_and_strict_tiers_survive(self):
        for seed in range(30):
            rows = slate(seed)
            rows[-1].update(score=100, tier=1)
            found = trial(rows)
            self.assertEqual(found[0], rows[0])
            self.assertNotIn(rows[-1], found)
            self.assertEqual(found, trial(rows[::-1]))
            self.assertGreater(len({r["style"] for r in found}), 1)
            self.assertEqual(trial(rows, fixed={"style"}), trial(rows,"off"))

    def test_sparse_unknown_or_single_source(self):
        rows = slate(7)
        for r in rows:
            r["reputation"]["source"] = "one"
        self.assertEqual(len(trial(rows)), 5)
        for r in rows[:4]:
            r.pop("style")
        report = {}
        self.assertEqual(trial(rows,report=report), trial(rows,"off"))
        self.assertEqual(report["missing"]["style"], 4)
        self.assertFalse(report["dimensions"])

    def test_unqualified_novelty_cannot_overcome_cap(self):
        rows = slate(1)
        for r in rows[5:]:
            r["score"] -= 10
        self.assertEqual(trial(rows), trial(rows, "off"))

    def test_missing_card_preserves_comparison_accounting(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "summary.json"
            compare = root / "compare.html"
            compare.write_text("sample")
            p.write_text(json.dumps({"restaurants":[{"card_html":str(root/"missing.html")}],
                                     "compare_html":str(compare)}))
            metrics = embed_images(p,fetch_image=lambda _: None,photos=0)["delivery_metrics"]
            self.assertEqual((metrics["missing_cards"],metrics["card_bytes"],metrics["comparison_bytes"]), (1,0,6))

    def test_native_us_and_taiwan_discovery(self):
        ot = opentable.create_catalog()
        with patch.object(opentable,"_area_center",return_value={}), patch.object(
                ot,"_listings",return_value=[dict(name="demo",area="NY",cuisine="Grill")]):
            self.assertEqual(ot.listing(SearchQuery(area="New York",market="US"))[0]["area_genre"],"NY / Grill")
        tw = inline.create_catalog()
        with patch.object(tw,"search",return_value=[dict(url="https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/-SampleBranchId",genres=["Soup"],country="TW")]) as search:
            self.assertEqual(tw.listing(SearchQuery(area="新北",market="TW"))[0]["area_genre"],"新北 / Soup")
            with self.assertRaises(ValueError):
                tw.listing(SearchQuery(area="New York",market="US"))
            search.assert_called_once()
