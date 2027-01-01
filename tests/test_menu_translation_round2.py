"""Selected-menu handoff quality gates: strict input and independently scoped text."""
import io
import json
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.menu_muse_cache import MenuMuseCache
from tabetai.application.menu_muse_workflow import (
    prepare, finish, finish_translations, parse_menu_json, _request, TRANSLATION_POLICY,
)


class CountingCache(MenuMuseCache):
    def __init__(self, directory, **kwargs):
        super().__init__(directory, **kwargs)
        self.translation_reads = 0

    def get_translation(self, *args, **kwargs):
        self.translation_reads += 1
        return super().get_translation(*args, **kwargs)


class MenuTranslationRoundTwoTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = CountingCache(self.root / "cache", enabled=True)
        self.summary = self.root / "summary.json"
        self.row = {"rank": 1, "name": "Fixture", "provider": "fixture", "market": "JP",
                    "url": "https://menu.example/shop/1", "menu_status": "complete", "menu_checked_at": time.time()}

    def native(self, items, locale="en", *, cache=None):
        self.summary.write_text(json.dumps({"restaurants": [{**self.row, "menu_items": items}]}, ensure_ascii=False))
        return prepare(self.summary, 1, locale, fetch=lambda *_: self.fail("unexpected image read"),
                       cache=cache or self.cache)

    def save(self, result, payload, *, cache=None):
        return finish_translations(result["run"], payload, cache=cache or self.cache)

    def cache_snapshot(self):
        return {str(p.relative_to(self.cache.directory)): p.read_bytes()
                for p in self.cache.directory.rglob("*.json")}

    def test_unknown_source_echo_and_null_do_not_create_target_cache_hit(self):
        rows = [{"name": "未知料理"}, {"name": "未確認"}]
        result = self.native(rows)
        values = {key: entry["text"] + " " if entry["text"] == "未知料理" else None
                  for key, entry in result["translation_pending"].items()}
        done = self.save(result, values)
        self.assertEqual(done["status"], "native")
        self.assertFalse(done["localization_complete"])
        self.assertEqual(set(done["translation_unresolved"]), set(values))
        self.assertTrue(all(item["name_translation"] is None for item in done["items"]))
        self.assertEqual([item["name_original"] for item in done["items"]], ["未知料理", "未確認"])
        self.assertEqual(self.cache_snapshot(), {})
        self.assertEqual(set(self.native(rows)["translation_pending"]), set(values))

    def test_explicit_preserved_attestation_reuses_only_exact_locale_and_policy(self):
        items = [{"name": "Fixture X7"}]
        first = self.native(items)
        key, entry = next(iter(first["translation_pending"].items()))
        def request_from(result):
            state = json.loads((Path(result["run"]) / "request.json").read_text())
            return _request(state["request"])
        self.cache.put_translation(request_from(first), {"name_original": entry["text"]}, "und", "en", "menu-text-v4",
                                   {"name_original": "stale v4"}, context=entry["context"])
        self.assertEqual(TRANSLATION_POLICY, "menu-text-v5")
        for locale in ("en", "ja", "ko", "zh-TW", "zh-CN"):
            result = self.native(items, locale)
            self.assertEqual(result["status"], "translation_required")
            key, entry = next(iter(result["translation_pending"].items()))
            done = self.save(result, {key: {"text": entry["text"], "status": "preserved"}})
            self.assertTrue(done["localization_complete"])
            self.assertEqual(done["items"][0]["name_translation"], "Fixture X7")
            self.assertEqual(self.native(items, locale)["status"], "native")

    def test_source_channel_and_option_collection_isolate_semantic_keys(self):
        rows = [{"name": "特選", "source_locale": "ja", "source": kind, "menu_group": "menu", "price_text": price,
                 "choices": ["標準"], "variations": ["標準"]}
                for kind, price in (("delivery", "100"), ("pickup", "120"))]
        result = self.native(rows)
        entries = list(result["translation_pending"].values())
        names = [entry for entry in entries if entry["field"] == "name_original"]
        self.assertEqual({entry["context"]["source_kind"] for entry in names}, {"delivery", "pickup"})
        options = [entry for entry in entries if entry["field"] == "variant_original"]
        self.assertEqual(len(options), 4)
        self.assertEqual({entry["context"]["option_collection"] for entry in options}, {"choices", "variations"})
        done = self.save(result, {key: "Translated " + entry["text"] for key, entry in result["translation_pending"].items()})
        self.assertTrue(done["localization_complete"])
        rows[0]["price_text"] = "130"
        self.assertEqual(self.native(rows)["status"], "native")

    def test_one_lookup_per_identical_text_key_and_official_value_not_overwritten(self):
        items = [{"name": "掲載商品", "source_locale": "ja", "price_text": str(i)} for i in range(20)]
        result = self.native(items)
        self.assertEqual(len(result["translation_pending"]), 1)
        self.assertEqual(self.cache.translation_reads, 1)
        original = "別の商品"
        one = {"name": "Official display", "name_original": original, "translation_locale": "en", "source_locale": "ja", "price_text": "100"}
        two = {"name": original, "source_locale": "ja", "price_text": "120"}
        result = self.native([one, two])
        key = next(iter(result["translation_pending"]))
        done = self.save(result, {key: "Localized display"})
        self.assertEqual([item["name_translation"] for item in done["items"]], ["Official display", "Localized display"])

    def test_invalid_translation_batch_validates_every_answer_before_cache_write(self):
        result = self.native([{"name": "Fixture A"}, {"name": "Fixture B"}])
        first, second = list(result["translation_pending"])
        for bad in ("\ud800", {"status": "preserved", "text": "invented"}, {"status": "wrong", "text": "Fixture B"}, []):
            with self.assertRaises(ValueError):
                self.save(result, {first: "Valid", second: bad})
            self.assertEqual(self.cache_snapshot(), {})
            self.assertEqual(set(json.loads((Path(result["run"]) / "translation-pending.json").read_text())), {first, second})

    def test_unresolved_first_batch_does_not_repeat_and_originals_remain(self):
        disabled = MenuMuseCache(self.root / "disabled", enabled=False)
        rows = [{"name": "Fixture " + str(i)} for i in range(103)]
        result = self.native(rows, cache=disabled)
        pending = result["translation_pending"]
        unresolved = next(iter(pending))
        response = {key: None if key == unresolved else "Translated " + entry["text"] for key, entry in pending.items()}
        next_batch = self.save(result, response, cache=disabled)
        self.assertEqual(len(next_batch["translation_pending"]), 3)
        self.assertNotIn(unresolved, next_batch["translation_pending"])
        done = self.save(next_batch, {key: "Translated " + entry["text"] for key, entry in next_batch["translation_pending"].items()}, cache=disabled)
        self.assertEqual(done["translation_unresolved"], [unresolved])
        self.assertEqual(len(done["items"]), 103)
        self.assertEqual(done["items"][0]["name_original"], "Fixture 0")
        self.assertIsNone(done["items"][0]["name_translation"])
        self.assertFalse(disabled.directory.exists())

    def test_strict_json_rejects_duplicate_ids_nested_keys_and_nonfinite_values(self):
        for raw in (b'{"id":"first","id":"other"}', b'{"items":[{"price":1,"price":2}]}',
                    b'{"price":NaN}', b'{"price":1e999}', b'{"text":"\\ud800"}'):
            with self.assertRaises(ValueError): parse_menu_json(raw)
        result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "tools/tabetai_cli.py"),
                                 "menu-save", "--run", str(self.root / "unused"), "--translations", "--brief"],
                                input=b'{"id":"first","id":"other"}', capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"duplicate menu JSON field", result.stdout + result.stderr)

    def test_malformed_recognition_fragment_never_reaches_cache(self):
        image = io.BytesIO(); Image.new("RGB", (64, 48), "white").save(image, format="PNG")
        self.summary.write_text(json.dumps({"restaurants": [{**self.row, "menu_status": "partial", "menu_photos": ["https://menu.example/a.png"]}]}))
        task = prepare(self.summary, 1, "en", fetch=lambda *_: image.getvalue(), cache=self.cache)
        base = {"schema_version": 1, "request": task["request"], "status": "complete",
                "inspected_pages": [{"asset_id": "s1", "page": 1}], "unresolved": [], "items": [{}]}
        before = self.cache_snapshot()
        for changes in ({}, {"items": [None]}, {"items": None}, {"inspected_pages": [None]},
                        {"inspected_pages": [{"asset_id": "s1"}]}, {"status": "not-valid"}):
            with self.assertRaises(ValueError): finish(task["run"], {**base, **changes}, cache=self.cache)
            self.assertEqual(self.cache_snapshot(), before)

    def test_visual_scope_changes_text_identity_but_price_and_asset_revision_do_not(self):
        from dataclasses import replace
        from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseRequest
        from tabetai.application.menu_muse_workflow import _translation_slots, _text_id
        a = MenuAsset("a", "https://menu.example/a.png", "a"*64, 1, scope_sha256="2"*64)
        b = MenuAsset("b", "https://menu.example/b.png", "a"*64, 1, scope_sha256="3"*64)
        request = MenuMuseRequest("shop", "fixture", "en", "v1", (a, b))
        def identity(asset, current, price):
            row = {"name_original": "特製", "source_locale": "ja", "sources": [{"asset_id": asset, "page": 1}], "price_display": price}
            *_, entry = next(_translation_slots([row], current, "und", {}))
            return _text_id(entry, "en")
        self.assertNotEqual(identity("a", request, "100"), identity("b", request, "100"))
        changed = replace(request, assets=(replace(a, sha256="c"*64, source_url="https://menu.example/a-new.png"), b))
        self.assertEqual(identity("a", request, "100"), identity("a", changed, "150"))
