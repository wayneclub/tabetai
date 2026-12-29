"""Offline tests for the machine-wide signed-out HTTP turn."""

from __future__ import annotations

import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
import urllib.request

from tabetai.providers.transport import paced
from tabetai.providers.transport.cooldown import Cooldown, cache_dir


class PacedTurnTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = tmp.name
        env = patch.dict(os.environ, {"TABETAI_CACHE_DIR": self.cache})
        env.start()
        self.addCleanup(env.stop)
        warm = patch("tabetai.providers.transport.paced.keepalive.warm_host")
        warm.start()
        self.addCleanup(warm.stop)

    def test_home_override_keeps_the_account_pace_directory(self):
        with patch.dict(os.environ, {"HOME": self.cache, "TABETAI_CACHE_DIR": ""}):
            os.environ.pop("TABETAI_CACHE_DIR", None)
            self.assertNotEqual(cache_dir(), os.path.join(self.cache, ".cache", "tabetai", "http"))
            self.assertTrue(str(paced.pace_path("search.daum.net")).startswith(cache_dir()))

    def test_a_paused_provider_does_not_send(self):
        Cooldown("kakao").start()
        request = urllib.request.Request("https://search.daum.net/search?w=tot&q=seongsu")
        with patch("urllib.request.urlopen", side_effect=AssertionError("paused Kakao must not be asked")):
            with self.assertRaises(HTTPError) as raised:
                with paced.urlopen(request, 1, "kakao"):
                    pass
        self.assertEqual(raised.exception.code, 429)

    def test_two_callers_keep_the_host_gap(self):
        starts = []

        class Response:
            def read(self, _limit=None):
                return b"{}"
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        def opened(_request, timeout=None):
            starts.append(time.monotonic())
            return Response()

        def ask():
            request = urllib.request.Request("https://api.catchtable.net/api/v6/search/keyword?q=ramen")
            with paced.urlopen(request, 1, "catchtable") as response:
                response.read()

        with patch("urllib.request.urlopen", side_effect=opened):
            workers = [threading.Thread(target=ask) for _ in range(2)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
        self.assertEqual(len(starts), 2)
        self.assertGreaterEqual(max(starts) - min(starts), paced.DEFAULT_INTERVAL_S * 0.8)
        self.assertTrue(Path(paced.pace_path("api.catchtable.net")).is_file())

    def test_a_read_only_post_is_marked_for_keepalive(self):
        seen = []

        class Response:
            def read(self, _limit=None):
                return b"[]"
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        def opened(request, timeout=None):
            seen.append(bool(getattr(request, "read_only", False)))
            return Response()

        request = urllib.request.Request(
            "https://www.tripadvisor.com/data/graphql/ids",
            data=b"[]",
            method="POST",
        )
        with patch("urllib.request.urlopen", side_effect=opened):
            with paced.urlopen(request, 1, "tripadvisor") as response:
                self.assertEqual(response.read(), b"[]")
        self.assertEqual(seen, [True])
