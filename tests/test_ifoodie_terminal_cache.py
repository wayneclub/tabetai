"""The two iFoodie menu lists remember only confirmed terminal pages briefly."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from tabetai.providers.clients import ifoodie
from tabetai.providers.transport import disk_cache, web
from tabetai.providers.transport.errors import status_error

FIXTURES = Path(__file__).parent / "fixtures" / "ifoodie"
BRANCH = "aaaaaaaaaaaaaaaaaaaaaaaa"
OTHER = "111111111111111111111111"


def answer(rows):
    return {"success": True, "response": rows, "info": {}}


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


class _Page:
    headers = {}

    def __init__(self, payload):
        self.body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, maximum):
        return self.body[:maximum]


class IFoodieTerminalCacheTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, TABETAI_CACHE_DIR=folder, TABETAI_PAUSE_DIR=folder, TABETAI_NO_CACHE="0"))
        self.enterContext(patch.object(disk_cache, "time", SimpleNamespace(time=lambda: self.now)))
        self.calls = []
        self.reply = self._normal
        self.enterContext(patch.object(web, "urlopen", side_effect=self._open))

    def _normal(self, path, offset, _query):
        return answer([]) if offset else fixture(path.rsplit("/", 2)[1])

    def _open(self, request, timeout, provider):
        self.assertEqual(provider, "ifoodie")
        parts = urlsplit(request.full_url)
        self.assertEqual(parts.hostname, "ifoodie.tw")
        query = parse_qs(parts.query)
        offset = int(query["offset"][0])
        self.calls.append((parts.path, offset, query))
        return _Page(self.reply(parts.path, offset, query))

    def test_both_lists_have_no_warm_requests_until_tail_expires(self):
        first_dishes = ifoodie.dishes(BRANCH)
        first_photos = ifoodie.menu_photos(BRANCH)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(len(first_dishes), 2)
        self.assertEqual(len(first_photos), 2)
        for seconds in (0, 299):
            self.now = 1000 + seconds
            self.assertEqual(ifoodie.dishes(BRANCH), first_dishes)
            self.assertEqual(ifoodie.menu_photos(BRANCH), first_photos)
            self.assertEqual(len(self.calls), 4)
        self.now = 1300
        self.assertEqual(ifoodie.dishes(BRANCH), first_dishes)
        self.assertEqual(ifoodie.menu_photos(BRANCH), first_photos)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual([offset for _, offset, _ in self.calls[-2:]], [2, 2])

    def test_expired_tail_finds_added_page(self):
        ifoodie.dishes(BRANCH)
        new = {"id": "new", "name": "New dish"}
        self.reply = lambda path, offset, query: answer([new]) if offset == 2 else self._normal(path, offset, query)
        self.now += 300
        rows = ifoodie.dishes(BRANCH)
        self.assertEqual(rows[-1], new)
        self.assertFalse(rows.partial)
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2, 2, 3])

    def test_changed_positive_prefix_does_not_reuse_a_recent_tail(self):
        ifoodie.dishes(BRANCH)
        self.now += 3599
        ifoodie.dishes(BRANCH)  # the terminal is refreshed while the positive page is still fresh
        self.now += 1
        updated = fixture("dish")
        updated["response"][0]["name"] = "Changed dish"
        self.reply = lambda _path, offset, _query: updated if offset == 0 else answer([])
        rows = ifoodie.dishes(BRANCH)
        self.assertEqual(rows[0]["name"], "Changed dish")
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2, 2, 0, 2])

    def test_scope_includes_branch_list_kind_and_query(self):
        ifoodie.dishes(BRANCH)
        ifoodie.dishes(OTHER)
        ifoodie.menu_photos(BRANCH)
        ifoodie._paged_rows(f"/restaurant/{BRANCH}/dish/", {"filter": "a"}, page_size=50)
        ifoodie._paged_rows(f"/restaurant/{BRANCH}/dish/", {"filter": "a"}, page_size=20)
        self.assertEqual(len(self.calls), 10)
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2] * 5)

    def test_no_cache_bypasses_positive_and_terminal_pages(self):
        ifoodie.dishes(BRANCH)
        self.now += 100
        with patch.dict(os.environ, TABETAI_NO_CACHE="1"):
            ifoodie.dishes(BRANCH)
            ifoodie.dishes(BRANCH)
        self.assertEqual(len(self.calls), 6)
        self.now = 1300
        ifoodie.dishes(BRANCH)
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2, 0, 2, 0, 2, 2])

    def test_first_page_empty_is_not_kept(self):
        self.reply = lambda *_: answer([])
        self.assertEqual(ifoodie.dishes(BRANCH), [])
        self.assertEqual(ifoodie.dishes(BRANCH), [])
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 0])

    def test_malformed_or_contradictory_tail_is_not_kept_even_if_large(self):
        bad_tails = [
            {"success": True, "info": {}},
            {"success": True, "response": [], "info": {"hasMore": True, "padding": "x" * 500}},
            {**answer([]), "error": "x" * 500},
            {"success": False, "response": [], "info": {}},
            {"success": True, "response": None, "info": {}},
            {"success": True, "response": [None], "info": {}},
            b"bad-json",
            b"<html>blocked</html>",
        ]
        for index, bad in enumerate(bad_tails):
            with self.subTest(bad=bad):
                branch = f"{index:024x}"
                self.reply = lambda path, offset, query: bad if offset else self._normal(path, offset, query)
                before = len(self.calls)
                try:
                    rows = ifoodie.dishes(branch)
                    self.assertTrue(rows.partial)
                except HTTPError as error:
                    self.assertEqual(error.code, 429)
                self.reply = self._normal
                self.assertEqual(len(ifoodie.dishes(branch)), 2)
                self.assertEqual([offset for _, offset, _ in self.calls[before:]], [0, 2, 2])

    def test_failed_followup_is_not_cached_and_retains_prior_rows(self):
        def fail(path, offset, query):
            if offset:
                raise OSError("timeout")
            return self._normal(path, offset, query)
        self.reply = fail
        rows = ifoodie.dishes(BRANCH)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows.partial)
        self.reply = self._normal
        self.assertFalse(ifoodie.dishes(BRANCH).partial)
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2, 2])

    def test_refusal_is_not_cached(self):
        for code in (401, 403, 429):
            branch = f"{code:024x}"
            def fail(path, offset, query):
                if offset:
                    raise status_error(ifoodie.API_BASE, code, "Refusal")
                return self._normal(path, offset, query)
            self.reply = fail
            before = len(self.calls)
            with self.assertRaises(HTTPError) as found:
                ifoodie.dishes(branch)
            self.assertEqual(found.exception.code, code)
            self.reply = self._normal
            self.assertEqual(len(ifoodie.dishes(branch)), 2)
            self.assertEqual([offset for _, offset, _ in self.calls[before:]], [0, 2, 2])

    def test_partial_prefix_never_enables_terminal_cache(self):
        bad = answer([{"id": "ok", "name": "Soup"}, {"id": "not-a-dish"}])
        self.reply = lambda _path, offset, _query: answer([]) if offset else bad
        self.assertTrue(ifoodie.dishes(BRANCH).partial)
        self.assertTrue(ifoodie.dishes(BRANCH).partial)
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2, 0, 2])

    def test_duplicate_prefix_and_blank_photo_rows_are_not_cached(self):
        for fetch, bad in (
            (ifoodie.dishes, answer([{"id": "x", "name": "Soup"}, {"id": "x", "name": "Soup"}])),
            (ifoodie.menu_photos, answer([{"id": "x", "url": "https://"}])),
        ):
            with self.subTest(fetch=fetch):
                self.reply = lambda _path, offset, _query: answer([]) if offset else bad
                before = len(self.calls)
                self.assertTrue(fetch(BRANCH).partial)
                self.assertTrue(fetch(BRANCH).partial)
                self.assertEqual(len(self.calls) - before, 4)

    def test_server_failure_does_not_become_terminal(self):
        def fail(path, offset, query):
            if offset:
                raise status_error(ifoodie.API_BASE, 503, "Unavailable")
            return self._normal(path, offset, query)
        self.reply = fail
        self.assertTrue(ifoodie.dishes(BRANCH).partial)
        self.reply = self._normal
        self.assertFalse(ifoodie.dishes(BRANCH).partial)
        self.assertEqual([offset for _, offset, _ in self.calls], [0, 2, 2])
