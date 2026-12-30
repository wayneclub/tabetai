"""Pure-HTTP TableCheck client that authenticates with a web session token.

This speaks the same production API the TableCheck diner web app uses
(``https://production.tablecheck.com``), authenticated as a signed-in diner
rather than with a partner API key. It is the authenticated counterpart to the
read-only, handoff-only :mod:`tabetai.providers.adapters.tablecheck` adapter.

How the web session works (as the official web app implements it):

* The browser keeps the session in a cookie named ``tablecheck_oauth_token``.
  Its value is ``encodeURIComponent(JSON.stringify(token))`` where ``token`` is
  an OAuth2 bundle::

      {"access_token": "...", "token_type": "Bearer",
       "expires_in": 3600, "refresh_token": "...", "created_at": 1766000000}

  ``created_at`` is a unix timestamp in seconds.
* A request is authenticated with ``Authorization: Bearer <access_token>``.
* The token is considered expired when ``floor(now) >= created_at + expires_in``.
* It is refreshed with ``POST /v2/user/token`` and the JSON body
  ``{"grant_type": "refresh_token", "refresh_token": "<refresh_token>"}``,
  which returns a fresh token bundle (the ``refresh_token`` itself rotates, so
  the new one must replace the old).

To use it, copy the ``tablecheck_oauth_token`` cookie value from a logged-in
browser (DevTools -> Application -> Cookies, or ``document.cookie``) and hand it
to the client via one of:

* ``TableCheckSession.from_cookie("<cookie value>")``
* the ``TABETAI_TABLECHECK_WEB_TOKEN`` environment variable (raw JSON or the
  URL-encoded cookie form), or
* ``TABETAI_TABLECHECK_TOKEN_FILE`` pointing at a JSON file the client both
  reads and (after each refresh) writes back, so the rotating refresh token
  survives across runs.

Only the Python standard library is used; no third-party HTTP dependency.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from tabetai.providers.transport import web

# Production configuration, read from the deployed web app's runtime config.
DEFAULT_AUTH_BASE = "https://production.tablecheck.com/"  # VITE_BASE_AUTH_API_URL
DEFAULT_API_BASE = "https://production.tablecheck.com/"   # VITE_BASE_API_URL
TOKEN_PATH = "v2/user/token"
REVOKE_PATH = "v2/user/revoke"
COOKIE_NAME = "tablecheck_oauth_token"

# Refresh this many seconds before the access token actually expires, so an
# in-flight request never races the clock.
DEFAULT_SKEW_S = 60.0
DEFAULT_TIMEOUT_S = 25.0
_MAX_BYTES = 8 * 1024 * 1024


class TableCheckAuthError(OSError):
    """The session could not be authenticated (no/expired token, refused refresh)."""

    def __init__(self, message: str, *, status: int | None = None, reason: str = "unauthorized"):
        super().__init__(message)
        self.code = status
        self.payload = {
            "provider": "tablecheck",
            "status": status,
            "reason": reason,
            "error": message,
        }


class TableCheckHTTPError(OSError):
    """A TableCheck API request failed (non-auth HTTP error or transport failure)."""

    def __init__(self, message: str, *, status: int | None = None, retry_after: str | None = None):
        super().__init__(message)
        self.code = status
        self.payload = {"provider": "tablecheck", "status": status, "error": message}
        if status == 429:
            self.payload["reason"] = "rate_limited"
            if retry_after is not None:
                try:
                    self.payload["retry_after_s"] = int(retry_after)
                except ValueError:
                    pass


@dataclass(frozen=True)
class WebToken:
    """An OAuth2 token bundle as stored in the ``tablecheck_oauth_token`` cookie."""

    access_token: str
    refresh_token: str | None = None
    token_type: str = "Bearer"
    expires_in: int = 3600
    created_at: int = 0

    @property
    def expires_at(self) -> int:
        return int(self.created_at) + int(self.expires_in)

    def is_expired(self, now: float, skew: float = DEFAULT_SKEW_S) -> bool:
        # Mirrors the web app: floor(now) >= created_at + expires_in (with skew).
        return math.floor(now) >= self.expires_at - skew

    def to_dict(self) -> dict:
        return {
            "access_token": self.access_token,
            "token_type": self.token_type,
            "expires_in": int(self.expires_in),
            "refresh_token": self.refresh_token,
            "created_at": int(self.created_at),
        }

    def to_cookie_value(self) -> str:
        """Re-encode as the browser cookie value (URL-encoded compact JSON)."""
        return urllib.parse.quote(json.dumps(self.to_dict(), separators=(",", ":")))

    @classmethod
    def from_dict(cls, data: dict, *, now: float | None = None) -> "WebToken":
        if not isinstance(data, dict):
            raise ValueError("TableCheck token must be a JSON object")
        access = str(data.get("access_token") or "").strip()
        if not access:
            raise ValueError("TableCheck token is missing access_token")
        created = data.get("created_at")
        if created is None:
            created = int(now if now is not None else time.time())
        refresh = data.get("refresh_token")
        return cls(
            access_token=access,
            refresh_token=str(refresh).strip() if refresh else None,
            token_type=str(data.get("token_type") or "Bearer"),
            expires_in=int(data.get("expires_in") or 3600),
            created_at=int(created),
        )

    @classmethod
    def from_cookie(cls, value: str, *, now: float | None = None) -> "WebToken":
        """Parse a raw ``tablecheck_oauth_token`` cookie value or raw JSON."""
        raw = (value or "").strip().strip('"').strip("'")
        if not raw:
            raise ValueError("empty TableCheck session token")
        # Strip a leading "tablecheck_oauth_token=" if the whole cookie pair was pasted.
        if raw.lower().startswith(COOKIE_NAME.lower() + "="):
            raw = raw.split("=", 1)[1].strip()
        for candidate in (raw, urllib.parse.unquote(raw)):
            try:
                data = json.loads(candidate)
            except (ValueError, TypeError):
                continue
            return cls.from_dict(data, now=now)
        raise ValueError("TableCheck session token is not valid JSON (expected the cookie value)")


class _FileTokenStore:
    """Load/save a :class:`WebToken` as JSON on disk, so refreshes persist."""

    def __init__(self, path: str | os.PathLike):
        self._path = Path(path)

    def load(self, *, now: float | None = None) -> WebToken | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        try:
            return WebToken.from_dict(data, now=now)
        except ValueError:
            return None

    def save(self, token: WebToken) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(token.to_dict()), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            pass  # Persistence is best-effort; the in-memory token still works.


def _validate_base(url: str) -> str:
    parts = urllib.parse.urlsplit((url or "").strip())
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.port not in (None, 443)
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("TableCheck base URL must be an HTTPS URL without embedded credentials.")
    return url.rstrip("/") + "/"


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    """Default transport: returns (status, headers, text). Never raises on HTTP status."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with web.once(req, timeout) as resp:
            raw = resp.read(_MAX_BYTES)
            return resp.status, dict(resp.headers), raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        raw = b""
        try:
            with err:
                raw = err.read(_MAX_BYTES)
        except Exception:
            pass
        return err.code, dict(err.headers or {}), raw.decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise TableCheckHTTPError(f"TableCheck request failed: {err}") from err


def _request_token(
    auth_base: str,
    body: dict,
    *,
    transport,
    timeout: float,
    clock,
    reject_reason: str,
) -> WebToken:
    """POST a token request (login or refresh) to ``v2/user/token`` and parse the bundle.

    Both the email/password login and the refresh-token grant hit the same
    endpoint; only the body differs:
      * login:   {"email": ..., "password": ..., "locale": ...}
      * refresh: {"grant_type": "refresh_token", "refresh_token": ...}
    """
    url = _validate_base(auth_base) + TOKEN_PATH
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    status, resp_headers, text = transport("POST", url, headers, data, timeout)
    if status in (400, 401, 403):
        raise TableCheckAuthError(
            "TableCheck rejected the credentials; sign in again.",
            status=status,
            reason=reject_reason,
        )
    if status != 200:
        raise TableCheckHTTPError(
            f"TableCheck token request failed (HTTP {status}).",
            status=status,
            retry_after=_header(resp_headers, "Retry-After"),
        )
    try:
        payload = json.loads(text) if text.strip() else {}
    except ValueError as err:
        raise TableCheckHTTPError("TableCheck token response was invalid JSON.") from err
    if isinstance(payload, dict) and isinstance(payload.get("token"), dict):
        payload = payload["token"]
    return WebToken.from_dict(payload, now=clock())


def login_token(
    email: str,
    password: str,
    *,
    locale: str = "en",
    auth_base: str | None = None,
    transport=None,
    timeout: float = DEFAULT_TIMEOUT_S,
    clock=time.time,
) -> WebToken:
    """Log in with email + password and return a fresh :class:`WebToken` (pure HTTP).

    Mirrors the official web app: ``POST /v2/user/token`` with the JSON body
    ``{"email", "password", "locale"}``. No browser, cookie, CSRF, or CAPTCHA is
    involved. Raises :class:`TableCheckAuthError` on bad credentials.
    """
    if not email or not password:
        raise TableCheckAuthError("TableCheck login needs an email and password.", reason="credentials_missing")
    base = auth_base or os.environ.get("TABETAI_TABLECHECK_AUTH_BASE") or DEFAULT_AUTH_BASE
    return _request_token(
        base,
        {"email": email, "password": password, "locale": locale},
        transport=transport or _urllib_transport,
        timeout=timeout,
        clock=clock,
        reject_reason="login_rejected",
    )


class TableCheckSession:
    """Authenticated, auto-refreshing TableCheck web API client (pure HTTP).

    Thread-safe: concurrent callers share one refresh (single-flight) so the
    rotating refresh token is never spent twice at once.
    """

    def __init__(
        self,
        token: WebToken | None = None,
        *,
        auth_base: str | None = None,
        api_base: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_S,
        skew: float = DEFAULT_SKEW_S,
        locale: str | None = None,
        transport=None,
        clock=time.time,
        token_store: _FileTokenStore | None = None,
        on_refresh=None,
    ):
        self._auth_base = _validate_base(auth_base or os.environ.get("TABETAI_TABLECHECK_AUTH_BASE") or DEFAULT_AUTH_BASE)
        self._api_base = _validate_base(api_base or os.environ.get("TABETAI_TABLECHECK_API_BASE") or DEFAULT_API_BASE)
        self._timeout = timeout
        self._skew = skew
        self._locale = locale
        self._transport = transport or _urllib_transport
        self._clock = clock
        self._store = token_store
        self._on_refresh = on_refresh
        self._lock = threading.Lock()
        self._token = token if token is not None else (self._store.load(now=clock()) if self._store else None)
        if self._token is None:
            raise TableCheckAuthError(
                "No TableCheck session token; pass one or set TABETAI_TABLECHECK_WEB_TOKEN / "
                "TABETAI_TABLECHECK_TOKEN_FILE.",
                reason="credentials_missing",
            )

    # ---- construction helpers -------------------------------------------------
    @classmethod
    def from_cookie(cls, cookie_value: str, **kwargs) -> "TableCheckSession":
        """Build a session from a raw ``tablecheck_oauth_token`` cookie value."""
        clock = kwargs.get("clock", time.time)
        return cls(WebToken.from_cookie(cookie_value, now=clock()), **kwargs)

    @classmethod
    def login(cls, email: str, password: str, *, locale: str = "en", **kwargs) -> "TableCheckSession":
        """Log in with email + password (pure HTTP) and return a ready session."""
        clock = kwargs.get("clock", time.time)
        token = login_token(
            email,
            password,
            locale=locale,
            auth_base=kwargs.get("auth_base") or os.environ.get("TABETAI_TABLECHECK_AUTH_BASE"),
            transport=kwargs.get("transport"),
            timeout=kwargs.get("timeout", DEFAULT_TIMEOUT_S),
            clock=clock,
        )
        session = cls(token, locale=locale, **kwargs)
        # Persist the freshly minted token so later runs can refresh it.
        if session._store is not None:
            session._store.save(token)
        return session

    @classmethod
    def from_env(cls, **kwargs) -> "TableCheckSession":
        """Build a session from env: a cookie/token, a token file, or email+password.

        Precedence: an existing token (``TABETAI_TABLECHECK_WEB_TOKEN`` or the
        token file) is used as-is; otherwise, if ``TABETAI_TABLECHECK_EMAIL`` and
        ``TABETAI_TABLECHECK_PASSWORD`` are set, it logs in to mint one.
        """
        clock = kwargs.get("clock", time.time)
        store = kwargs.pop("token_store", None)
        file_path = os.environ.get("TABETAI_TABLECHECK_TOKEN_FILE")
        if store is None and file_path:
            store = _FileTokenStore(file_path)
        raw = os.environ.get("TABETAI_TABLECHECK_WEB_TOKEN")
        token = WebToken.from_cookie(raw, now=clock()) if raw else None
        if token is None and (store is None or store.load(now=clock()) is None):
            email = os.environ.get("TABETAI_TABLECHECK_EMAIL")
            password = os.environ.get("TABETAI_TABLECHECK_PASSWORD")
            if email and password:
                return cls.login(email, password, token_store=store, **kwargs)
        return cls(token, token_store=store, **kwargs)

    @classmethod
    def maybe_from_env(cls, **kwargs) -> "TableCheckSession | None":
        """Like :meth:`from_env`, but return None when nothing is configured.

        Never raises for a missing token: callers can fall back to the
        unauthenticated/handoff path when no session is available.
        """
        has_config = any(
            os.environ.get(k)
            for k in (
                "TABETAI_TABLECHECK_WEB_TOKEN",
                "TABETAI_TABLECHECK_TOKEN_FILE",
                "TABETAI_TABLECHECK_EMAIL",
            )
        )
        if not has_config:
            return None
        try:
            return cls.from_env(**kwargs)
        except TableCheckAuthError:
            return None

    # ---- token state ----------------------------------------------------------
    @property
    def token(self) -> WebToken:
        return self._token

    def _store_token(self, token: WebToken) -> None:
        self._token = token
        if self._store is not None:
            self._store.save(token)
        if self._on_refresh is not None:
            try:
                self._on_refresh(token)
            except Exception:
                pass

    def access_token(self) -> str:
        """Return a currently-valid access token, refreshing first if needed."""
        self._ensure_fresh()
        return self._token.access_token

    def _ensure_fresh(self) -> None:
        if not self._token.is_expired(self._clock(), self._skew):
            return
        self.refresh()

    def refresh(self, *, force: bool = False) -> WebToken:
        """Exchange the refresh token for a fresh bundle. Single-flight across threads."""
        with self._lock:
            # Another thread may have refreshed while we waited for the lock.
            if not force and not self._token.is_expired(self._clock(), self._skew):
                return self._token
            refresh_token = self._token.refresh_token
            if not refresh_token:
                raise TableCheckAuthError(
                    "TableCheck session has no refresh_token; sign in again and re-copy the cookie.",
                    reason="refresh_missing",
                )
            token = _request_token(
                self._auth_base,
                {"grant_type": "refresh_token", "refresh_token": refresh_token},
                transport=self._transport,
                timeout=self._timeout,
                clock=self._clock,
                reject_reason="refresh_rejected",
            )
            # The server may omit a new refresh token; keep the old one if so.
            if not token.refresh_token:
                token = replace(token, refresh_token=refresh_token)
            self._store_token(token)
            return token

    # ---- requests -------------------------------------------------------------
    def _json_headers(self) -> dict:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self._locale:
            headers["Accept-Language"] = self._locale
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: dict | None = None,
        headers: dict | None = None,
        _retry: bool = True,
    ) -> dict:
        """Call an authenticated TableCheck API path and return parsed JSON.

        ``path`` is relative to the API base, e.g. ``"v2/user"`` or
        ``"v2/shops/some-slug"``. On a 401 the token is force-refreshed once and
        the request retried.
        """
        self._ensure_fresh()
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, "")})
        url = self._api_base + path.lstrip("/") + (f"?{query}" if query else "")
        req_headers = self._json_headers()
        if self._locale and "Accept-Language" not in req_headers:
            req_headers["Accept-Language"] = self._locale
        req_headers.update(headers or {})
        req_headers["Authorization"] = f"{self._token.token_type or 'Bearer'} {self._token.access_token}"
        body = json.dumps(json_body, separators=(",", ":")).encode("utf-8") if json_body is not None else None

        status, resp_headers, text = self._transport(method.upper(), url, req_headers, body, self._timeout)

        if status == 401 and _retry and self._token.refresh_token:
            self.refresh(force=True)
            return self.request(
                method, path, params=params, json_body=json_body, headers=headers, _retry=False
            )
        if status in (401, 403):
            raise TableCheckAuthError(
                "TableCheck API refused the session token.", status=status
            )
        if status == 429:
            raise TableCheckHTTPError(
                "TableCheck API rate limit reached; retry after cooldown.",
                status=429,
                retry_after=_header(resp_headers, "Retry-After"),
            )
        if not 200 <= status < 300:
            raise TableCheckHTTPError(f"TableCheck API HTTP {status}.", status=status)
        if not text.strip():
            return {}
        try:
            return json.loads(text)
        except ValueError as err:
            raise TableCheckHTTPError("TableCheck API returned invalid JSON.") from err

    def get(self, path: str, params: dict | None = None, **kwargs) -> dict:
        return self.request("GET", path, params=params, **kwargs)

    # ---- convenience endpoints ------------------------------------------------
    def user(self) -> dict:
        """The signed-in diner (``GET /v2/user``)."""
        return self.get("v2/user")

    def shop(self, slug: str, *, locale: str | None = None) -> dict:
        """Raw shop payload (``GET /v2/shops/{slug}`` -> ``{"shops": [...]}``)."""
        if not slug:
            raise ValueError("shop() needs a TableCheck shop slug")
        return self.get(
            f"v2/shops/{urllib.parse.quote(slug, safe='')}",
            {"locale": locale or self._locale},
        )

    def gallery(self, slug: str, *, page: int = 0, locale: str | None = None) -> dict:
        """Shop photo gallery (``GET /v2/gallery?shop_slug=...`` -> ``{"images": [...]}``)."""
        if not slug:
            raise ValueError("gallery() needs a TableCheck shop slug")
        return self.get("v2/gallery", {"shop_slug": slug, "page": page, "locale": locale or self._locale})

    def revoke(self) -> None:
        """Revoke the current session (``POST /v2/user/revoke``)."""
        refresh_token = self._token.refresh_token
        if not refresh_token:
            return
        url = self._auth_base + REVOKE_PATH
        body = json.dumps({"refresh_token": refresh_token}, separators=(",", ":")).encode("utf-8")
        self._transport("POST", url, self._json_headers(), body, self._timeout)


def _header(headers: dict, name: str) -> str | None:
    if not headers:
        return None
    lower = name.lower()
    for key, value in headers.items():
        if str(key).lower() == lower:
            return value
    return None


def create_session(**kwargs) -> TableCheckSession:
    """Build a session from the environment (cookie/file), honoring overrides."""
    return TableCheckSession.from_env(**kwargs)
