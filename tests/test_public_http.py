"""Exercise connection reuse and pacing without real network requests."""
from collections import deque
from http.client import RemoteDisconnected
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.providers.http import PublicHTTP

URL = "https://tabelog.com/en/tokyo/A1301/rstLst/"


class Response:
    def __init__(self, status=200, headers=None):
        self.status = status
        self.headers = headers or {}
        self.will_close = False

    def read(self, limit):
        return b"<html>test</html>"

    def close(self):
        pass


class TransportTest(unittest.TestCase):
    def transport(self, replies, *, proxy=None):
        replies = deque(replies)
        times, connections = [], []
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

            def request(self, method, path, headers):
                self.sock = object()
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
                           interval=1.5, use_cache=False),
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

    def test_throttle_stops_following_reads(self):
        client, starts, _ = self.transport([Response(429)])
        for _ in range(2):
            with self.assertRaises(HTTPError) as error:
                client.fetch(URL, {})
            self.assertEqual(error.exception.code, 429)
        self.assertEqual(starts, [0])

    def test_redirect_cannot_leave_official_https(self):
        client, starts, _ = self.transport([Response(302, {"Location": "https://example.invalid/"})])
        with self.assertRaises(ValueError):
            client.fetch(URL, {})
        self.assertEqual(starts, [0])
