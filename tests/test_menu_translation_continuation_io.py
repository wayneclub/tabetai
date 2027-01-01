"""One validated slot pass and timely local reads across menu continuations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import time
import unittest

from tabetai.application import menu_muse_workflow as flow
from tabetai.application.menu_muse_cache import MenuMuseCache


class CountingCache(MenuMuseCache):
    def __init__(self, directory, **kwargs):
        super().__init__(directory, **kwargs)
        self.reads = 0
        self.writes = 0

    def get_translation(self, *args, **kwargs):
        self.reads += 1
        return super().get_translation(*args, **kwargs)

    def put_translation(self, *args, **kwargs):
        self.writes += 1
        return super().put_translation(*args, **kwargs)


class ContinuationIOTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.summary = self.root / "summary.json"
        self.cache = CountingCache(self.root / "cache", enabled=True)

    def native(self, rows, cache=None):
        self.summary.write_text(json.dumps({"restaurants": [{
            "rank": 1, "name": "Fixture", "provider": "fixture", "market": "JP",
            "url": "https://fixture.invalid/shop", "menu_status": "complete",
            "menu_checked_at": time.time(), "menu_source_locale": "ja", "menu_items": rows,
        }]}, ensure_ascii=False), encoding="utf-8")
        return flow.prepare(self.summary, 1, "en", fetch=lambda *_: self.fail("unexpected image read"),
                            cache=self.cache if cache is None else cache)

    def rows(self, count):
        return [{"name": f"試験限定品 {i:04d}", "source_locale": "ja",
                 "source_url": "https://fixture.invalid/shop/menu", "price_text": str(i+100)}
                for i in range(count)]

    def remaining_entries(self, response):
        root = Path(response["run"])
        state = json.loads((root / "request.json").read_text(encoding="utf-8"))
        items = json.loads((root / "result.json").read_text(encoding="utf-8"))["items"]
        req = flow._request(state["request"])
        slots = flow._keyed_translation_slots(items, req, state["source_locale"], state["source_attribution"])
        pending = set(response["translation_pending"])
        return req, [(entry, key) for _, _, _, entry, key in slots if key not in pending]

    def answers(self, response):
        return {key: "Fixture English " + entry["text"] for key, entry in response["translation_pending"].items()}

    def test_late_valid_l1_hit_is_used_without_extra_host_batch(self):
        rows = self.rows(105)
        first = self.native(rows)
        self.assertEqual(len(first["translation_pending"]), 100)
        self.assertEqual(self.cache.reads, 100)  # not all 105 future fields
        request, future = self.remaining_entries(first)
        self.assertEqual(len(future), 5)
        # Simulate an independently completed exact local translation while
        # this run waits. No negative decision was persisted for these keys.
        for entry, _ in future:
            flow._cache_text(self.cache, request, entry, "Fresh fixture " + entry["text"])
        with patch.object(flow, "_translation_base_context", wraps=flow._translation_base_context) as context, \
                patch.object(flow, "_text_id", wraps=flow._text_id) as identity:
            final = flow.finish_translations(first["run"], self.answers(first), cache=self.cache)
        self.assertEqual(context.call_count, len(rows))
        self.assertEqual(identity.call_count, len(rows))
        self.assertFalse(final["translation_pending"])
        self.assertTrue(final["localization_complete"])
        self.assertEqual(self.cache.reads, 105)
        self.assertEqual(self.cache.writes, 105)
        self.assertEqual([r["name_original"] for r in final["items"]], [r["name"] for r in rows])
        self.assertEqual([r["name_translation"] for r in final["items"][-5:]],
                         ["Fresh fixture "+r["name"] for r in rows[-5:]])
        before = self.cache.reads
        warm = self.native(rows)
        self.assertTrue(warm["localization_complete"])
        self.assertFalse(warm["translation_pending"])
        self.assertEqual(self.cache.reads-before, 105)

    def test_deferred_lookup_expiry_is_checked_when_field_becomes_presentable(self):
        now = [10]
        cache = CountingCache(self.root / "expiring", enabled=True, clock=lambda: now[0], ttl_seconds=10)
        rows = self.rows(102)
        first = self.native(rows, cache)
        req, future = self.remaining_entries(first)
        for entry, _ in future:
            flow._cache_text(cache, req, entry, "Initially fresh " + entry["text"])
        now[0] = 20  # exact expiry
        second = flow.finish_translations(first["run"], self.answers(first), cache=cache)
        self.assertEqual(set(second["translation_pending"]), {key for _, key in future})
        self.assertEqual(cache.reads, 102)
        final = flow.finish_translations(second["run"], self.answers(second), cache=cache)
        self.assertTrue(final["localization_complete"])
        self.assertNotIn("Initially fresh", str(final["items"]))

    def test_character_limit_does_not_hide_a_later_shorter_field(self):
        rows = [{"name": text, "source_locale": "ja"} for text in ("試験甲乙丙", "試験甲乙丙丁戊己", "試験")]
        with patch.object(flow, "MAX_TRANSLATION_CHARS", 10):
            first = self.native(rows)
            self.assertEqual([e["text"] for e in first["translation_pending"].values()],
                             ["試験甲乙丙", "試験"])
            self.assertEqual(self.cache.reads, 2)
            second = flow.finish_translations(first["run"], self.answers(first), cache=self.cache)
            self.assertEqual([e["text"] for e in second["translation_pending"].values()],
                             ["試験甲乙丙丁戊己"])
            final = flow.finish_translations(second["run"], self.answers(second), cache=self.cache)
        self.assertTrue(final["localization_complete"])
        self.assertEqual(self.cache.reads, 3)
        self.assertEqual(len(final["items"]), 3)

    def test_no_cache_duplicate_and_explicit_unresolved_continuation(self):
        cache = CountingCache(self.root / "disabled", enabled=False)
        rows = self.rows(103)
        rows.append({**rows[0], "price_text": "999"})
        first = self.native(rows, cache)
        self.assertEqual(len(first["translation_pending"]), 100)
        payload = self.answers(first)
        unresolved = next(iter(first["translation_pending"]))
        payload[unresolved] = None
        second = flow.finish_translations(first["run"], payload, cache=cache)
        self.assertEqual(len(second["translation_pending"]), 3)
        self.assertNotIn(unresolved, second["translation_pending"])
        final = flow.finish_translations(second["run"], self.answers(second), cache=cache)
        self.assertFalse(final["localization_complete"])
        self.assertEqual(final["translation_unresolved"], [unresolved])
        self.assertEqual(len(final["items"]), len(rows))
        self.assertIsNone(final["items"][0]["name_translation"])
        self.assertIsNone(final["items"][-1]["name_translation"])
        self.assertEqual(final["items"][-1]["price_text"], "999")
        self.assertEqual(cache.reads, 0)
        self.assertEqual(cache.writes, 0)
        self.assertFalse(cache.directory.exists())


if __name__ == "__main__":
    unittest.main()
