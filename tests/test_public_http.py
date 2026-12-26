"""Exercise connection reuse and pacing without real network requests."""
from collections import deque
import gzip
from http.client import RemoteDisconnected
from pathlib import Path
import sys
import threading
import time
import unittest
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.providers.transport.http import PublicHTTP, _ttl_for
from tabetai.providers.transport.turnstile import Unneeded

URL = "https://tabelog.com/en/tokyo/A1301/rstLst/"


class Response:
    def __init__(self, status=200, headers=None, body=b"<html>test</html>"):
        self.status = status
        self.headers = headers or {}
        self.will_close = False
        self.body = body

    def read(self, limit):
        return self.body[:limit]

    def close(self):
        pass


class TransportTest(unittest.TestCase):
    def transport(self, replies, *, proxy=None, **options):
        replies = deque(replies)
        times, connections, connected = [], [], []
        self.connected = connected
        current = [0.0]

        def sleep(delay):
            current[0] += delay

        class Connection:
            def __init__(self, host, port, **kwargs):
                self.sock = None
                self.target = (host, port)
                self.tunnel = None
                connections.append(self)

            def set_tunnel(self, host, port):
                self.tunnel = (host, port)

            def connect(self):
                self.sock = object()
                connected.append(current[0])

            def request(self, method, path, headers):
                self.headers = headers
                times.append(current[0])

            def getresponse(self):
                next_response = replies.popleft()
                if isinstance(next_response, Exception):
                    raise next_response
                return next_response

            def close(self):
                self.sock = None

        return (PublicHTTP(factory=Connection, proxy_for=lambda _: proxy,
                           clock=lambda: current[0], sleep=sleep,
                           interval=1.5, use_cache=False, **options),
                times, connections)

    def test_reuses_tunnel_and_keeps_start_interval(self):
        client, starts, conns = self.transport([Response(), Response(), Response()],
                                               proxy="http://proxy.invalid:3128")
        for _ in range(3):
            self.assertIn("test", client.fetch(URL, {}))
        self.assertEqual(starts, [0, 1.5, 3])
        self.assertEqual(len(conns), 1)
        self.assertEqual(conns[0].target, ("proxy.invalid", 3128))
        self.assertEqual(conns[0].tunnel, ("tabelog.com", 443))
        client.close()
        self.assertIsNone(conns[0].sock)

    def test_stale_connection_reopens_once_at_normal_rate(self):
        client, starts, conns = self.transport([Response(), RemoteDisconnected(), Response()])
        client.fetch(URL, {})
        self.assertIn("test", client.fetch(URL, {}))
        self.assertEqual(starts, [0, 1.5, 3])
        self.assertEqual(len(conns), 2)

    def test_handshake_overlaps_the_gate_without_an_earlier_request(self):
        client, starts, conns = self.transport([Response(), Response()])
        client.fetch(URL, {})
        client.close()
        client.fetch(URL, {})
        self.assertEqual(starts, [0, 1.5])
        self.assertEqual(self.connected, [0, 0])
        self.assertEqual(len(conns), 2)

    def test_warm_connection_sends_nothing_and_is_reused(self):
        client, starts, conns = self.transport([Response()])
        client.warm("tabelog.com", 1)
        deadline = time.monotonic() + 2
        while not any(pool.qsize() for pool in list(client._pools.values())) and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual((starts, client.stats["network"]), ([], 0))
        client.fetch(URL, {})
        self.assertEqual((starts, len(conns)), ([0], 1))

    def test_throttle_stops_following_reads(self):
        client, starts, _ = self.transport([Response(429)])
        for _ in range(2):
            with self.assertRaises(HTTPError) as error:
                client.fetch(URL, {})
            self.assertEqual(error.exception.code, 429)
        self.assertEqual(starts, [0])

    def test_queued_request_stops_if_blocked_during_pacing(self):
        client, starts, _ = self.transport([Response()])
        def throttle(url):
            client._blocked = 429
        client._pace = throttle
        with self.assertRaises(HTTPError) as error:
            client.fetch(URL, {})
        self.assertEqual(error.exception.code, 429)
        self.assertEqual(starts, [])

    def queued(self, busy, *waiting):
        """Queue requests in this order behind one that is being started, and return who starts when."""
        client, starts, _ = self.transport([Response() for _ in range(len(waiting) + 1)])
        order, threads = [], []
        plain = client._take_slot
        client._take_slot = lambda url: (order.append(url), plain(url))
        errors = []

        def fetch(url):
            try:
                client.fetch(url, {})
            except OSError as error:
                errors.append((url, type(error)))
        with client._turns.turn("first"):
            for n, url in enumerate(waiting, 1):
                threads.append(threading.Thread(target=fetch, args=(url,)))
                threads[-1].start()
                deadline = time.monotonic() + 2
                while len(client._turns._waiting) < n and time.monotonic() < deadline:
                    time.sleep(0.002)
            busy(client)
        for thread in threads:
            thread.join(2)
        return client, order, errors, starts

    def test_restaurant_pages_go_before_reviews(self):
        reviews, one, two = f"{URL}1/dtlrvwlst/", f"{URL}2/", f"{URL}3/"
        _, order, _, starts = self.queued(lambda client: None, reviews, one, two)
        self.assertEqual((order, len(starts)), ([one, two, reviews], 3))

    def test_a_page_that_only_the_card_needs_goes_after_reviews(self):
        menu, reviews, shop = f"{URL}1/dtlmenu/", f"{URL}1/dtlrvwlst/", f"{URL}2/"
        client, starts, _ = self.transport([Response()] * 4)
        order, plain = [], client._take_slot
        client._take_slot = lambda url: (order.append(url), plain(url))
        client.put_off([f"{URL}1/dtlmenu/"])
        threads = [threading.Thread(target=client.fetch, args=(url, {})) for url in (menu, reviews, shop)]
        with client._turns.turn("first"):
            for n, thread in enumerate(threads, 1):
                thread.start()
                deadline = time.monotonic() + 2
                while len(client._turns._waiting) < n and time.monotonic() < deadline:
                    time.sleep(0.002)
        for thread in threads:
            thread.join(2)
        self.assertEqual(order, [shop, reviews, menu])

    def test_forgotten_page_leaves_the_queue_until_it_is_asked_for_again(self):
        lost, kept = f"{URL}1/", f"{URL}2/"
        client, order, errors, starts = self.queued(lambda client: client.forget([lost]), lost, kept)
        self.assertEqual((order, errors, len(starts)), ([kept], [(lost, Unneeded)], 1))
        client.fetch(lost, {})
        self.assertEqual(order, [kept, lost])

    def test_redirect_cannot_leave_official_https(self):
        client, starts, _ = self.transport([Response(302, {"Location": "https://example.invalid/"})])
        with self.assertRaises(ValueError):
            client.fetch(URL, {})
        self.assertEqual(starts, [0])

    def test_binary_transport_preserves_bytes_and_reuses_connection(self):
        body = b"\xff\xd8\xfftest\xff\xd9"
        client, starts, conns = self.transport([Response(body=body), Response(body=body)],
                                               allowed_hosts={"tblg.k-img.com"}, binary=True)
        for _ in range(2):
            self.assertEqual(client.fetch("https://tblg.k-img.com/a.jpg", {}), body)
        self.assertEqual(len(conns), 1)
        self.assertEqual(starts, [0, 1.5])
        client.close()

    def test_binary_size_and_redirect_limits(self):
        client, _, _ = self.transport([Response(body=b"too long")], binary=True, max_bytes=3)
        with self.assertRaises(OSError):
            client.fetch(URL, {})
        client.close()

        client, starts, _ = self.transport([Response(302, {"Location": "https://tabelog.com/"})],
                                           binary=True, allowed_hosts={"tblg.k-img.com"})
        with self.assertRaises(ValueError):
            client.fetch("https://tblg.k-img.com/a.jpg", {})
        self.assertEqual(starts, [0])
        client.close()

    def test_gzip_text_is_negotiated_decoded_and_size_limited(self):
        text = "<html>寿司</html>"
        client, _, conns = self.transport([Response(headers={"Content-Encoding": "gzip"}, body=gzip.compress(text.encode()))])
        self.assertEqual(client.fetch(URL, {}), text)
        self.assertEqual(conns[0].headers["Accept-Encoding"], "gzip")
        client.close()
        client, _, _ = self.transport([Response(headers={"Content-Encoding": "gzip"}, body=gzip.compress(b"x" * 100))], max_bytes=40)
        with self.assertRaises(OSError):
            client.fetch(URL, {})
        client.close()

    def test_redirect_reuses_pooled_connection(self):
        client, starts, conns = self.transport([
            Response(301, {"Location": "https://tabelog.com/en/tokyo/A1301/"}, b"moved"),
            Response(200, body=b"<html>ok</html>"),
        ])
        self.assertIn("ok", client.fetch(URL, {}))
        self.assertEqual(len(conns), 1)
        self.assertEqual(starts, [0, 1.5])
        client.close()

    def test_ttl_treats_canonical_area_list_as_search_list(self):
        self.assertEqual(_ttl_for("https://tabelog.com/tw/tokyo/A1301/A130101/?SrtT=rt"), 3600.0)
        self.assertEqual(_ttl_for("https://tabelog.com/tw/tokyo/A1301/A130101/rstLst/?SrtT=rt"), 3600.0)
        self.assertEqual(_ttl_for("https://tabelog.com/tw/tokyo/A1301/A130101/13001234/"), 12 * 3600.0)
        self.assertEqual(_ttl_for("https://tabelog.com/tw/tokyo/A1301/A130101/13001234/party/"), 12 * 3600.0)
        self.assertEqual(_ttl_for("https://tabelog.com/tw/tokyo/A1301/A130101/13001234/dtlrvwlst/?srt=visit"), 72 * 3600.0)
        self.assertEqual(_ttl_for("https://tabelog.com/tw/tokyo/A1301/A130101/?svd=20261223&vac_net=1"), 90.0)

    def test_pacing_persists_across_processes(self):
        from tempfile import TemporaryDirectory
        slept = []
        with TemporaryDirectory() as tmp:
            first = PublicHTTP(interval=0.5, cache_dir=tmp, sleep=slept.append)
            first._pace(URL)
            self.assertEqual(slept, [])
            # A second client simulates a fresh process with empty in-memory _next_start.
            second = PublicHTTP(interval=0.5, cache_dir=tmp, sleep=slept.append)
            second._pace(URL)
        self.assertEqual(len(slept), 1)
        self.assertGreater(slept[0], 0.0)
