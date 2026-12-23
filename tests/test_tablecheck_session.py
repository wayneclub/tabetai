import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.accounts import tablecheck_session as tcs
from tabetai.providers.accounts.tablecheck_session import (
    TableCheckAuthError,
    TableCheckHTTPError,
    TableCheckSession,
    WebToken,
)


def _cookie_value(**over) -> str:
    token = {
        "access_token": "access-1",
        "token_type": "Bearer",
        "expires_in": 3600,
        "refresh_token": "refresh-1",
        "created_at": 1_000_000,
        **over,
    }
    return urllib.parse.quote(json.dumps(token))


class FakeTransport:
    """Programmable transport recording every call as (method, url, headers, body)."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append(
            (method, url, dict(headers), json.loads(body) if body else None)
        )
        if not self._responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        status, payload = self._responses.pop(0)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return status, {}, text


class WebTokenParsingTest(unittest.TestCase):
    def test_parses_url_encoded_cookie_value(self):
        token = WebToken.from_cookie(_cookie_value())
        self.assertEqual(token.access_token, "access-1")
        self.assertEqual(token.refresh_token, "refresh-1")
        self.assertEqual(token.expires_at, 1_003_600)

    def test_parses_raw_json_and_cookie_pair(self):
        raw = json.dumps({"access_token": "a", "refresh_token": "r", "expires_in": 10, "created_at": 5})
        self.assertEqual(WebToken.from_cookie(raw).access_token, "a")
        pair = f"tablecheck_oauth_token={_cookie_value(access_token='pair')}"
        self.assertEqual(WebToken.from_cookie(pair).access_token, "pair")

    def test_missing_created_at_defaults_to_now(self):
        token = WebToken.from_dict({"access_token": "a", "expires_in": 100}, now=500)
        self.assertEqual(token.created_at, 500)

    def test_expiry_matches_web_app_rule_with_skew(self):
        token = WebToken.from_cookie(_cookie_value(created_at=1000, expires_in=100))
        self.assertFalse(token.is_expired(now=1000, skew=0))
        self.assertTrue(token.is_expired(now=1100, skew=0))  # floor(now) >= created+expires
        self.assertTrue(token.is_expired(now=1050, skew=60))  # skew brings it forward

    def test_rejects_empty_or_invalid(self):
        with self.assertRaises(ValueError):
            WebToken.from_cookie("")
        with self.assertRaises(ValueError):
            WebToken.from_cookie("not json at all")
        with self.assertRaises(ValueError):
            WebToken.from_dict({"expires_in": 10})  # no access_token


class SessionRequestTest(unittest.TestCase):
    def _session(self, transport, *, now=1_000_000, **kw):
        token = WebToken.from_cookie(_cookie_value(), now=now)
        return TableCheckSession(token, transport=transport, clock=lambda: now, **kw)

    def test_attaches_bearer_and_returns_json(self):
        transport = FakeTransport([(200, {"shop": {"name": "Fixture"}})])
        sess = self._session(transport, now=1_000_000)  # fresh token
        out = sess.shop("ginza-sushi")
        self.assertEqual(out["shop"]["name"], "Fixture")
        method, url, headers, _ = transport.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(url, "https://production.tablecheck.com/v2/shops/ginza-sushi")
        self.assertEqual(headers["Authorization"], "Bearer access-1")

    def test_refreshes_before_request_when_expired(self):
        transport = FakeTransport([
            (200, {"access_token": "access-2", "refresh_token": "refresh-2",
                   "expires_in": 3600, "created_at": 2_000_000}),
            (200, {"shop": {"name": "After refresh"}}),
        ])
        # now is well past the original token's expiry (1_003_600)
        sess = self._session(transport, now=2_000_000)
        out = sess.shop("x")
        self.assertEqual(out["shop"]["name"], "After refresh")

        refresh_call, shop_call = transport.calls
        self.assertEqual(refresh_call[0], "POST")
        self.assertEqual(refresh_call[1], "https://production.tablecheck.com/v2/user/token")
        self.assertEqual(refresh_call[3], {"grant_type": "refresh_token", "refresh_token": "refresh-1"})
        # The new access token (and rotated refresh token) are used afterwards.
        self.assertEqual(shop_call[2]["Authorization"], "Bearer access-2")
        self.assertEqual(sess.token.refresh_token, "refresh-2")

    def test_retries_once_on_401_then_refreshes(self):
        transport = FakeTransport([
            (401, {"error": "expired"}),
            (200, {"access_token": "access-3", "refresh_token": "refresh-3",
                   "expires_in": 3600, "created_at": 1_000_000}),
            (200, {"ok": True}),
        ])
        sess = self._session(transport, now=1_000_000)  # looks fresh, but server says 401
        out = sess.get("v2/user")
        self.assertEqual(out, {"ok": True})
        self.assertEqual([c[0] for c in transport.calls], ["GET", "POST", "GET"])
        self.assertEqual(transport.calls[2][2]["Authorization"], "Bearer access-3")

    def test_keeps_old_refresh_token_when_server_omits_new_one(self):
        transport = FakeTransport([
            (200, {"access_token": "access-9", "expires_in": 3600, "created_at": 2_000_000}),
            (200, {"ok": True}),
        ])
        sess = self._session(transport, now=2_000_000)
        sess.get("v2/user")
        self.assertEqual(sess.token.refresh_token, "refresh-1")

    def test_refresh_rejected_raises_auth_error(self):
        transport = FakeTransport([(401, {"error": "invalid_grant"})])
        sess = self._session(transport, now=2_000_000)  # expired -> forces refresh
        with self.assertRaises(TableCheckAuthError) as ctx:
            sess.user()
        self.assertEqual(ctx.exception.payload["reason"], "refresh_rejected")

    def test_missing_refresh_token_raises_on_refresh(self):
        token = WebToken.from_cookie(_cookie_value(refresh_token=None), now=2_000_000)
        sess = TableCheckSession(token, transport=FakeTransport([]), clock=lambda: 2_000_000)
        with self.assertRaises(TableCheckAuthError) as ctx:
            sess.access_token()
        self.assertEqual(ctx.exception.payload["reason"], "refresh_missing")

    def test_rate_limited_raises_http_error(self):
        transport = FakeTransport([(429, {"error": "slow down"})])
        sess = self._session(transport, now=1_000_000)
        with self.assertRaises(TableCheckHTTPError) as ctx:
            sess.gallery("x")
        self.assertEqual(ctx.exception.code, 429)

    def test_shop_and_gallery_hit_real_v2_endpoints(self):
        transport = FakeTransport([(200, {"shops": [{"slug": "x"}]}), (200, {"images": []})])
        sess = self._session(transport, now=1_000_000)
        sess.shop("ginza-sushi", locale="zh-TW")
        sess.gallery("ginza-sushi")
        self.assertEqual(
            transport.calls[0][1],
            "https://production.tablecheck.com/v2/shops/ginza-sushi?locale=zh-TW",
        )
        self.assertIn("v2/gallery?shop_slug=ginza-sushi", transport.calls[1][1])


class SessionLoginTest(unittest.TestCase):
    def test_login_posts_email_password_and_returns_session(self):
        transport = FakeTransport([
            (200, {"access_token": "acc", "refresh_token": "ref",
                   "expires_in": 3600, "created_at": 1_000_000}),
        ])
        sess = TableCheckSession.login(
            "diner@example.com", "hunter2", locale="en",
            transport=transport, clock=lambda: 1_000_000,
        )
        self.assertEqual(sess.token.access_token, "acc")
        method, url, _, body = transport.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://production.tablecheck.com/v2/user/token")
        self.assertEqual(body, {"email": "diner@example.com", "password": "hunter2", "locale": "en"})

    def test_login_rejected_raises_auth_error(self):
        transport = FakeTransport([(400, {"error": "invalid_grant"})])
        with self.assertRaises(TableCheckAuthError) as ctx:
            TableCheckSession.login("x@example.com", "bad", transport=transport, clock=lambda: 1)
        self.assertEqual(ctx.exception.payload["reason"], "login_rejected")

    def test_from_env_logs_in_with_credentials_when_no_token(self):
        transport = FakeTransport([
            (200, {"access_token": "acc", "refresh_token": "ref",
                   "expires_in": 3600, "created_at": 1_000_000}),
        ])
        env = {"TABETAI_TABLECHECK_EMAIL": "d@example.com", "TABETAI_TABLECHECK_PASSWORD": "pw"}
        with patch.dict(os.environ, env, clear=True):
            sess = TableCheckSession.from_env(transport=transport, clock=lambda: 1_000_000)
        self.assertEqual(sess.token.access_token, "acc")
        self.assertEqual(transport.calls[0][3]["email"], "d@example.com")

    def test_maybe_from_env_returns_none_when_unconfigured(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(TableCheckSession.maybe_from_env())


class SessionConstructionTest(unittest.TestCase):
    def test_requires_a_token(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(TableCheckAuthError) as ctx:
                TableCheckSession()
            self.assertEqual(ctx.exception.payload["reason"], "credentials_missing")

    def test_from_env_reads_web_token(self):
        with patch.dict(os.environ, {"TABETAI_TABLECHECK_WEB_TOKEN": _cookie_value()}, clear=True):
            sess = TableCheckSession.from_env(transport=FakeTransport([]), clock=lambda: 1_000_000)
            self.assertEqual(sess.token.access_token, "access-1")

    def test_file_store_persists_rotated_token(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "token.json"
            path.write_text(json.dumps(WebToken.from_cookie(_cookie_value()).to_dict()))
            with patch.dict(os.environ, {"TABETAI_TABLECHECK_TOKEN_FILE": str(path)}, clear=True):
                transport = FakeTransport([
                    (200, {"access_token": "access-R", "refresh_token": "refresh-R",
                           "expires_in": 3600, "created_at": 2_000_000}),
                    (200, {"ok": True}),
                ])
                sess = TableCheckSession.from_env(transport=transport, clock=lambda: 2_000_000)
                sess.get("v2/user")
            saved = json.loads(path.read_text())
            self.assertEqual(saved["access_token"], "access-R")
            self.assertEqual(saved["refresh_token"], "refresh-R")


if __name__ == "__main__":
    unittest.main()
