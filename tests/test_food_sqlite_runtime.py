"""Runtime food queries stay scoped, lazy and faithful after the DB migration."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from tabetai.application.food.world import suggestions
from tabetai.domain.market_food import BUNDLED, vocabulary_for
from tabetai.domain.regional_profiles import CatalogProfileView, concerns, profile, restriction_eligible
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.localization.food_topics import food_topics
from tabetai.providers.clients import chope, eatigo, hungry_hub, ifoodie, korean_query, openrice, wongnai

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class CountingCatalog:
    """Record real indexed calls; a normal guide cannot read an entire lexical table."""

    def __init__(self, delegate):
        self.delegate = delegate
        self.calls = Counter()

    def __getattr__(self, name):
        if name in {"core", "market_configs", "profiles", "lexical_records", "refs", "japan", "japan_topology"}:
            raise AssertionError("Unexpected full-catalog read: " + name)
        function = getattr(self.delegate, name)
        if not callable(function):
            return function

        def read(*args, **kwargs):
            self.calls[(name, args)] += 1
            return function(*args, **kwargs)
        return read


class FoodSQLiteRuntimeTest(unittest.TestCase):
    def test_421_guide_and_city_golden_with_hard_exclusions(self):
        # Exact Stage-A baseline from 4ac77345. Only new language/evidence
        # metadata is excluded from the baseline; all old exact labels, rank,
        # recipe origin/content, search values, scope and restrictions remain.
        rows = []

        def recorded(result, language):
            for row in result["directions"]:
                expected = BUNDLED.entities[row["id"]]["labels"].get(language)
                if expected:
                    self.assertEqual(row["name"], expected)
                    self.assertEqual(row["name_language"], language)
                    self.assertFalse(row["name_fallback"])
                    self.assertEqual(row["name_source"], {"ref_id": row["id"], "evidence": "search_only"})
                self.assertEqual(row["evidence"], "search_only")
                if "recipe" in row:
                    self.assertEqual(row["recipe"]["scope"], "typical_example")
                for field in ("name", "name_language", "name_fallback", "name_source", "evidence"):
                    row.pop(field, None)
            return result

        for market, pack in sorted(BUNDLED.markets.items()):
            for language in ("en", "ja", "ko", "zh-TW", "zh-CN"):
                for rule in ("usual", "no_pork", "egg", "shellfish"):
                    options = {"rules": [{"hard": True, "key": rule}]} if rule != "usual" else {}
                    rows.append((market, language, rule,
                                 recorded(suggestions(BUNDLED, {"market": market}, language, **options), language)))
            for city in sorted(pack["cities"]):
                rows.append((market, city, "city", recorded(suggestions(BUNDLED, {"market": market, "city": city}, "en"), "en")))
        self.assertEqual(len(rows), 421)
        self.assertEqual(digest(rows), "038c851be71465fb9d25cbd7e6fcd0e133063c606d18b55ab6c18924fed3fb8f")

    def test_all_provider_query_aliases_byte_equivalent(self):
        expected = (
            (ifoodie, 74, "ffbc2fed24f0c7366d5e90cd7bd0885d6fc8a4ee457c2c2a548f5b0f05df351c"),
            (korean_query, 80, "cd1e8dd7eba471337ef032090e03839c854eceb7a35b75cc0dfba1050eef4b9e"),
            (openrice, 97, "31dc737675e147b3f261df0633f03af6a085f0ec66a5265088bd556bf98b3cd8"),
            (wongnai, 98, "c82d05a4f05dcffe6b4c9dc5634f3880dfff672de0743c79b8107bb6ae38f776"),
            (chope, 128, "9fe3ce409d46bb9b9a977297e84ea27d1f5e84b823b25dacd87860b770978216"),
            (eatigo, 170, "96ed08b5d4dee1feaca6a2efb9429f4f794a271b7f238e1a9c35c340c575461c"),
            (hungry_hub, 167, "0c75edef7879ee9700e9a329af5bcf1294fc17413c1acf99c8bbfceaf9bf2078"),
        )
        for provider, count, golden in expected:
            with self.subTest(provider=provider.__name__):
                aliases = provider._cuisine_aliases()
                self.assertEqual(len(aliases), count)
                self.assertEqual(digest(aliases), golden)
        self.assertNotEqual(BUNDLED.route_query("冷麵", "TW"), BUNDLED.route_query("冷麵", "KR"))

    def test_selected_scope_and_profile_origin_are_point_reads(self):
        catalog = CountingCatalog(bundled_catalog())
        book = vocabulary_for(catalog, "HK")
        self.assertEqual(tuple(book.markets), ("HK",))
        self.assertEqual(catalog.calls, Counter({("core_entities", ()): 1, ("market_config", ("HK",)): 1}))
        result = suggestions(book, {"market": "HK"}, "en")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["directions"]), 4)
        profiles = [(args, count) for (name, args), count in catalog.calls.items() if name == "profile"]
        self.assertTrue(profiles)
        self.assertTrue(all(count == 1 for _, count in profiles), profiles)
        self.assertEqual(sum(count for (name, _), count in catalog.calls.items() if name == "by_canonical"), 4)
        self.assertFalse(any(name in {"lookup", "situations", "trend_watch", "trend_feed", "topic_lookup"}
                             for name, _ in catalog.calls))
        view = CatalogProfileView(catalog, "HK")
        example = profile("hot_pot", view=view)["recipe"]
        self.assertEqual((example["market"], example["profile_source"], example["scope"]),
                         ("TW", "same_release_cross_market", "typical_example"))
        self.assertEqual(example["dietary_status"], "unverified")
        self.assertTrue(example["confirm_with_venue"])
        concerns("hot_pot", view=view)
        restriction_eligible("hot_pot", view=view)
        self.assertEqual(catalog.calls[("profile", ("hot_pot",))], 2)  # same guide + explicit new view
        self.assertEqual(profile("not_a_food", view=view), {})

    def test_unreviewed_preview_never_qualifies_for_hard_dietary_filters(self):
        actual = bundled_catalog()

        class Preview(CountingCatalog):
            channel = "local_preview"
            trusted_dietary_policy = False

            def profile(self, key, requested_market=None):
                row = self.delegate.profile(key, requested_market=requested_market)
                if row and key == "gamjatang":
                    row.pop("check_scope", None)  # simulate unreviewed removal of the caution
                return row

        preview = Preview(actual)
        view = CatalogProfileView(preview, "KR")
        self.assertTrue(profile("gamjatang", view=view))
        self.assertFalse(restriction_eligible("gamjatang", view=view))
        self.assertFalse(restriction_eligible("tteokbokki", view=view))  # unchanged preview row is not trusted either
        book = vocabulary_for(preview, "KR")
        usual = suggestions(book, {"market": "KR"}, "en", catalog=preview, profile_view=view)
        self.assertTrue(usual["directions"])
        limited = suggestions(book, {"market": "KR"}, "en", catalog=preview, profile_view=view,
                              rules=[{"key": "no_pork", "hard": True}])
        self.assertEqual((limited["status"], limited["directions"], limited["restriction_status"]),
                         ("no_match", [], "unreviewed_preview"))
        self.assertTrue(limited["requires_menu_check"])
        self.assertEqual(limited["dietary_status"], "unverified")
        trending = suggestions(book, {"market": "KR"}, "en", catalog=preview, profile_view=view,
                               topic="trending", rules=[{"key": "no_pork", "hard": True}])
        self.assertEqual((trending["status"], trending["directions"], trending["restriction_status"]),
                         ("no_match", [], "unreviewed_preview"))
        self.assertTrue(restriction_eligible("tteokbokki", view=CatalogProfileView(actual, "KR")))

    def test_japanese_topic_index_exact_precedence_and_lookup(self):
        catalog = bundled_catalog()
        topology = json.loads((ROOT / "editorial/food-authoring/legacy/FOOD-TOPOLOGY.json").read_text(encoding="utf-8"))
        expected = {}
        for node in topology["nodes"]:
            if node.get("type") not in ("dish", "ingredient"):
                continue
            labels = node.get("label") or {}
            ja = str(labels.get("ja") or "").strip()
            if not ja or ja in {"屋台", "居酒屋", "ファミリーレストラン"}:
                continue
            shown = {"zh-TW": str(labels.get("zh-TW") or ja), "en": str(labels.get("en") or ja),
                     "ko": str(labels.get("ko") or labels.get("en") or ja)}
            for spelling in (ja, *labels.values()):
                word = str(spelling or "").strip().casefold()
                if word:
                    expected.setdefault(word, (ja, shown))
        actual = {word: catalog.topic_lookup(word) for word in expected}
        self.assertEqual(len(actual), 290)
        self.assertEqual(digest(actual), "ec53ee5df1ed8d737a586d3b91b60256eaa15de3bc29686673cec67f8255f2d3")
        self.assertIsNone(catalog.topic_lookup("not a dish"))
        self.assertEqual(food_topics([{"label": "oden", "count": 2}, {"label": "おでん", "count": 4},
                                      {"label": "stairs", "count": 6}], "en"), [{"label": "Oden", "count": 4}])

    def test_nonfood_import_does_not_open_catalog_or_alias_maps(self):
        script = '''
from unittest.mock import patch
from tabetai.knowledge import catalog
with patch.object(catalog, "bundled_catalog", side_effect=AssertionError("eager catalog read")):
    from tabetai.domain import market_food
    from tabetai.providers.clients import chope, eatigo, hungry_hub, ifoodie, korean_query, openrice, wongnai
    from tabetai.localization import food_topics
    from tabetai.commands import food
    for module in (chope, eatigo, hungry_hub, ifoodie, korean_query, openrice, wongnai):
        assert module._cuisine_aliases.cache_info().currsize == 0
'''
        completed = subprocess.run([sys.executable, "-B", "-c", script], cwd=ROOT, capture_output=True, text=True,
                                   env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}, timeout=20)
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
