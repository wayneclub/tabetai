"""Offline knowledge commands share one release and do not load venue workflows."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from food_fixtures import NOW, corpus, records
from tabetai.knowledge.catalog import CatalogError, bundled_catalog
from tabetai.knowledge.db_schema import fold, normalize
from tabetai.storage import food_index
from tabetai.storage.food_catalog import display_label, exact_label, lexical_matches, names_of, resolve_identity
from tabetai.storage.food_repository import FoodRepository

ROOT = Path(__file__).resolve().parents[1]


class FoodReadBoundaryTest(TestCase):
    def test_normal_read_cli_does_not_load_evaluation_providers_or_memory(self):
        program = """
import contextlib, io, json, sys
from tools.run_tests import _block_network
attempts = _block_network()
from tabetai.entry import main
output = io.StringIO()
with contextlib.redirect_stdout(output):
    main()
forbidden = ("tabetai.cli", "tabetai.commands.food", "tabetai.providers.registry",
             "tabetai.providers.adapters", "tabetai.application.recommendation",
             "tabetai.application.food.memory", "tabetai.application.food.evaluation",
             "tabetai.presentation.muse", "tabetai.storage.food_index")
print(json.dumps({"answer": json.loads(output.getvalue()), "network": attempts,
                  "forbidden": sorted(name for name in sys.modules
                                      if any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden))}))
"""
        for args in (
            ["guide", "--market", "KR", "--area", "Seoul", "--topic", "rainy day", "--no-memory"],
            ["resolve", "--market", "KR", "--term", "막국수", "--reference-examples"],
            ["paths", "--market", "KR", "--term", "떡국"],
        ):
            with self.subTest(args=args), TemporaryDirectory() as home:
                result = subprocess.run([sys.executable, "-c", program, "food", *args], cwd=ROOT,
                                        env={**os.environ, "HOME": home, "PYTHONDONTWRITEBYTECODE": "1"},
                                        check=True, capture_output=True, text=True)
                payload = json.loads(result.stdout)
                self.assertEqual(payload["answer"]["operation"], args[0])
                self.assertEqual(payload["network"], [])
                self.assertEqual(payload["forbidden"], [])

    def test_read_modes_share_date_validation(self):
        from tabetai.commands.food_arguments import parse_read_args
        from tabetai.commands.arguments import parse_args
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO

        for day in ("bad", "2027-02-30", "2000-01-01", "2099-01-01"):
            args = ["food", "guide", "--market", "JP", "--date", day]
            results = []
            for parse in (parse_read_args, parse_args):
                out, err = StringIO(), StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    try:
                        result = vars(parse(args))
                        results.append((0, result, err.getvalue()))
                    except SystemExit as exc:
                        results.append((exc.code, out.getvalue(), err.getvalue()))
            self.assertEqual(results[0], results[1], day)

    def test_identity_wrappers_share_the_pinned_catalog_contract(self):
        catalog = bundled_catalog()
        repo = FoodRepository(catalog)
        # Folded Japanese/Taiwanese labels and ambiguous identities retain all refs.
        for term in ("牛肉麵", "担々麺", "鹽酥雞", "막국수", "Jambalaya", "dish_family:tacos", "no_such_food"):
            self.assertEqual(repo.resolve_identity(term), resolve_identity(term, catalog=catalog))
            self.assertEqual(repo.names_of(term), names_of(term, catalog=catalog))
        self.assertEqual(len(repo.resolve_identity("牛肉麵")), 2)
        self.assertEqual(repo.display_label("sushi", "zh-TW"), display_label("sushi", "zh-TW", catalog=catalog))
        self.assertEqual(repo.exact_label("beef", "ingredient", "zh-TW"),
                         exact_label("beef", "ingredient", "zh-TW", catalog=catalog))
        self.assertEqual(repo.exact_label("beef", "ingredient", "zh-TW"), "牛肉")
        self.assertEqual(repo.lexical_matches(["阿給", "막국수"]), lexical_matches(["阿給", "막국수"], catalog=catalog))
        self.assertEqual(repo.reference_examples("dish_variant:makguksu", "막국수", "KR"),
                         catalog.reference_examples("dish_variant:makguksu", "막국수", "KR"))

    def test_facade_never_bulk_loads_or_caches_a_revoked_authority(self):
        catalog = bundled_catalog()
        proxy = Mock(wraps=catalog)
        proxy.lookup.side_effect = [catalog.lookup("寿司"), CatalogError("withdrawn")]
        proxy.refs.side_effect = AssertionError("bulk read")
        proxy.lexical_records.side_effect = AssertionError("bulk read")
        repo = FoodRepository(proxy)
        self.assertTrue(repo.resolve_identity("寿司"))
        with self.assertRaisesRegex(CatalogError, "withdrawn"):
            repo.resolve_identity("寿司")
        self.assertEqual(proxy.lookup.call_count, 2)

    def test_draft_index_and_catalog_use_one_normalization(self):
        self.assertIs(food_index.normalize, normalize)
        self.assertIs(food_index.fold, fold)
        for text, expected in ((" 担々麺 ", "擔擔麵"), ("ＡＩ　寿司", "ai 壽司")):
            self.assertEqual(fold(text), expected)

    def test_corpus_index_validates_the_same_loaded_snapshot_once(self):
        with TemporaryDirectory() as folder:
            path = corpus(folder)
            with patch.object(food_index, "load_corpus", wraps=food_index.load_corpus) as load, \
                    patch.object(food_index, "validate_records", wraps=food_index.validate_records) as validate:
                index = food_index.FoodIndex.open(path, as_of=NOW)
            self.assertEqual(load.call_count, 1)
            self.assertEqual(validate.call_count, 1)
            self.assertEqual(set(index.claims), {row["id"] for row in records()["claim"]})
