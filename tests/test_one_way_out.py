"""Every request leaves through providers/transport/, so no part can skip the turn or the pause of a site."""
import ast
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

from tabetai.providers.transport import browser_http, web
from tabetai.providers.transport.cooldown import Cooldown

PKG = Path(__file__).resolve().parents[1] / "src" / "tabetai"
TRANSPORT = PKG / "providers" / "transport"
SENDS = {"urllib.request": {"urlopen", "build_opener", "install_opener", "urlretrieve", "OpenerDirector", "HTTPRedirectHandler",
                            "HTTPSHandler", "HTTPHandler"},
         "http.client": {"HTTPConnection", "HTTPSConnection"}}
LIBRARIES = {"curl_cffi", "requests", "httpx", "aiohttp", "urllib3", "websocket", "websockets", "socket", "ssl"}
OWN_SOCKET = {"worker.py"}  # talks to its own commands through a file on this machine


def senders(source):
    """Names in `source` that can open a connection, however they are imported."""
    tree, modules, found = ast.parse(source), {}, []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name.split(".")[0] in LIBRARIES:
                    found.append(item.name)
                modules[item.asname or item.name] = item.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if node.module.split(".")[0] in LIBRARIES:
                found.append(node.module)
            for item in node.names:
                if item.name in SENDS.get(node.module, ()):
                    found.append(f"{node.module}.{item.name}")
                modules[item.asname or item.name] = f"{node.module}.{item.name}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            owner = ast.unparse(node.value)
            if node.attr in SENDS.get(modules.get(owner, owner), ()):
                found.append(f"{owner}.{node.attr}")
    return found


class OneWayOutTest(unittest.TestCase):
    def test_only_the_transport_opens_connections(self):
        for path in PKG.rglob("*.py"):
            if TRANSPORT in path.parents or str(path.relative_to(PKG)) in OWN_SOCKET:
                continue
            with self.subTest(path.relative_to(PKG)):
                self.assertEqual(senders(path.read_text(encoding="utf-8")), [], "send it through providers/transport/web.py")

    def test_the_check_sees_each_way_around(self):
        for source in ("import urllib.request\nurllib.request.urlopen(x)", "from urllib.request import urlopen as go",
                       "from urllib import request\nrequest.urlopen(x)", "import urllib.request as r\nr.build_opener()",
                       "def f():\n    from curl_cffi import requests", "import http.client\nhttp.client.HTTPSConnection(h)",
                       "from http.client import HTTPSConnection", "import socket"):
            self.assertTrue(senders(source), source)
        self.assertEqual(senders("from urllib.request import Request\nfrom http.client import HTTPException"), [])

    def test_only_host_turn_spaces_requests(self):
        for path in TRANSPORT.glob("*.py"):
            if path.name not in ("host_turn.py", "machine_lock.py"):
                self.assertNotIn("machine_lock(", path.read_text(encoding="utf-8"), path.name)

    def test_an_account_page_heeds_the_pause_of_its_site_and_starts_one(self):
        request = Request("https://tabelog.com/account/", headers={"Cookie": "a=b"})
        limit = HTTPError(request.full_url, 429, "", {"Retry-After": "240"}, None)
        with TemporaryDirectory() as cache, patch.dict("os.environ", {"TABETAI_CACHE_DIR": cache, "TABETAI_PAUSE_DIR": cache}), \
                patch.object(web.keepalive, "warm_host"), patch.object(web, "once", side_effect=limit) as sent:
            for _ in range(2):
                with self.assertRaises(HTTPError), web.urlopen(request, 1, "tabelog", follow=False):
                    pass
            sent.assert_called_once()
            self.assertGreater(Cooldown("tabelog").remaining(), 200)

    def test_a_guest_page_read_as_a_browser_pauses_its_site_too(self):
        class Session:
            asked = 0

            def get(self, url, **_):
                self.asked += 1
                return Namespace(status_code=429, headers={"Retry-After": "240"}, url=url, text="")

        session = Session()
        with TemporaryDirectory() as cache, patch.dict("os.environ", {"TABETAI_CACHE_DIR": cache, "TABETAI_PAUSE_DIR": cache}), \
                patch.object(browser_http._GUEST, "session", session, create=True):
            self.assertEqual(browser_http.guest_page("https://www.rednote.com/a", 1, "rednote"), (429, "https://www.rednote.com/a", ""))
            with self.assertRaises(HTTPError):
                browser_http.guest_page("https://www.rednote.com/b", 1, "rednote")
        self.assertEqual(session.asked, 1)

    def test_a_request_that_changes_something_is_never_marked_safe_to_repeat(self):
        request = Request("https://example.com/sign-in", data=b"{}", method="POST")
        with patch("urllib.request.urlopen"):
            web.once(request, 1)
        self.assertFalse(getattr(request, "read_only", False))


if __name__ == "__main__":
    unittest.main()
