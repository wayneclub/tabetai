"""Offline tests for the machine-wide signed-out HTTP turn."""

from __future__ import annotations

import os
import threading
import time
import unittest
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
import urllib.request

from tabetai.providers import registry
from tabetai.providers.transport import browser_http, http, paced
from tabetai.providers.transport.cooldown import Cooldown, cache_dir, refusal


class PacedCase(unittest.TestCase):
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


class PacedTurnTest(PacedCase):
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


class Reply:
    def __init__(self, body=b"{}", wait=0.0):
        self.body, self.wait = body, wait

    def read(self, _limit=None):
        time.sleep(self.wait)
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class PacedOverlapTest(PacedCase):
    def ask(self, url, provider):
        with paced.urlopen(urllib.request.Request(url), 1, provider) as response:
            response.read()

    def together(self, *calls):
        workers = [threading.Thread(target=self.ask, args=call) for call in calls]
        began = time.monotonic()
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        return time.monotonic() - began

    def test_a_slow_platform_does_not_hold_up_another(self):
        with patch("urllib.request.urlopen", side_effect=lambda *_a, **_k: Reply(wait=0.4)):
            took = self.together(*((f"https://{name}.test/", name) for name in ("yelp", "kakao", "ifoodie", "resy")))
        self.assertLess(took, 1.0)

    def test_reads_of_one_host_overlap_after_the_gap(self):
        with patch("urllib.request.urlopen", side_effect=lambda *_a, **_k: Reply(wait=1.0)):
            took = self.together(*[("https://place-api.map.kakao.com/", "kakao")] * 2)
        self.assertGreaterEqual(took, 1.0 + paced.DEFAULT_INTERVAL_S * 0.8)
        self.assertLess(took, 1.9)

    def test_naver_is_still_asked_one_call_at_a_time(self):
        busy, most = [], []

        class Watched(Reply):
            def read(self, _limit=None):
                busy.append(1)
                most.append(len(busy))
                time.sleep(0.2)
                busy.pop()
                return b"{}"

        with patch("urllib.request.urlopen", side_effect=lambda *_a, **_k: Watched()):
            self.together(*[("https://api.place.naver.com/graphql", "naver")] * 3)
        self.assertEqual(most, [1, 1, 1])

    def test_a_cache_that_cannot_be_written_does_not_stop_a_read(self):
        blocker = Path(self.cache) / "file"
        blocker.write_text("")
        with patch.dict(os.environ, {"TABETAI_CACHE_DIR": str(blocker / "below")}), \
             patch("urllib.request.urlopen", side_effect=lambda *_a, **_k: Reply()):
            self.ask("https://ifoodie.tw/", "ifoodie")
            browser_http._wait_for_start("unwritable.test", "https://unwritable.test/")
            http.PublicHTTP(use_cache=False)._pace("https://tabelog.com/")


class RateLimitTest(PacedCase):
    """A platform that names its wait is left alone for that long."""

    def test_every_signed_out_client_records_the_wait(self):
        pages = {
            "naver": "https://m.place.naver.com/restaurant/1234567/home",
            "kakao": "https://place.map.kakao.com/1234567",
            "yelp": "https://www.yelp.com/biz/some-place",
            "ifoodie": "https://ifoodie.tw/restaurant/5f0b0a0a2756dd1a2b3c4d5e",
            "tripadvisor": "https://www.tripadvisor.com/Restaurant_Review-g60763-d425358-Reviews-X-New_York.html",
        }
        for name, url in pages.items():
            headers = Message()
            headers["Retry-After"] = "240"
            limited = HTTPError(url, 429, "limited", headers, None)
            self.addCleanup(limited.close)
            with self.subTest(provider=name), patch("urllib.request.urlopen", side_effect=limited):
                with self.assertRaises(HTTPError) as raised:
                    registry.resolve(name).catalog().detail(url, "tw")
                self.assertEqual(refusal(raised.exception)[0], 429)
                self.assertGreater(Cooldown(name).remaining(), 200)
