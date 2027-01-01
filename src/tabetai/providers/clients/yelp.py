"""Read public Yelp business details and reviews over plain HTTP GraphQL.

Yelp's HTML pages (/biz/..., /search, /search/snippet, /biz/{id}/props) are
gated by DataDome, whereas POST https://www.yelp.com/gql/batch accepts
persisted queries without cookies when the request carries the same Apollo
and browser fetch headers the site itself sends. Keyword listing uses
``genericBusinessSearch`` on that endpoint. The public menu page
``/menu/{alias}`` still answers plain HTTP and carries the full schema.org
menu when Yelp publishes one.

Most business operations require Yelp's 22-character ``encBizId`` rather than
the URL alias slug. ``GetBizPageInternalLinksSdui`` resolves either form through
``businessByEncidOrAlias``. ``EncBizIdPool`` keeps a local alias <-> encBizId
cache (similar in purpose to ``venue_index.py`` for Tabelog URLs) and fills
itself from that lookup and from any GraphQL response that includes both
``alias`` and ``encid``.

Persisted query ``documentId`` hashes come from Yelp's public web bundle and
can rotate on frontend deployments; keep them centralized in ``DOCUMENTS`` and
raise ``YelpQueryError`` when Yelp rejects a hash or returns GraphQL errors.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import threading
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from tabetai.providers.transport.disk_cache import replace_file
from tabetai.providers.transport.reading import PAGE_S, reader, send

GQL_URL = "https://www.yelp.com/gql/batch"
ORIGIN = "https://www.yelp.com"
REFERER = "https://www.yelp.com/"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_SEC_CH_UA = '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"'
_ACCEPT_LANGUAGE = "en-US,en;q=0.9"
_LOCALE_SETTINGS: dict[str, tuple[str, str]] = {
    "tw": ("www.yelp.com.tw", "zh-TW,zh;q=0.9"),
    "cn": ("www.yelp.com", "zh-CN,zh;q=0.9"),
    "ja": ("www.yelp.co.jp", "ja-JP,ja;q=0.9"),
    "jp": ("www.yelp.co.jp", "ja-JP,ja;q=0.9"),
    "kr": ("www.yelp.com", "ko-KR,ko;q=0.9"),
    "th": ("www.yelp.com", "th-TH,th;q=0.9"),
    "en": ("www.yelp.com", "en-US,en;q=0.9"),
}


def locale_settings(locale: str | None) -> tuple[str, str]:
    """Return ``(host, accept_language)`` for a Tabetai locale."""
    return _LOCALE_SETTINGS.get((locale or "").strip().lower(), ("www.yelp.com", _ACCEPT_LANGUAGE))
_MAX_BODY = 8 * 1024 * 1024
_ENC_BIZ_ID_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")
_YELP_HOSTS = frozenset({"www.yelp.com", "yelp.com", "m.yelp.com"})

# Verified against Yelp's web bundle on 2026-12-28 over plain urllib.request.
DOCUMENTS: dict[str, str] = {
    "GetSuggestions": "8543686314472d18bee98d2ad20e165e9fb31ff695d513cfc48df5e4a5a6a422",
    "GetBizPageInternalLinksSdui": "d82cd9d2becc908a7757a7ef0c669dda6e48b470cfa7aa3a2f9c86e05e1b7952",
    "GetBusinessReviewFeed": "dc826b1825d439ff8c6e55d1362cb1dd1222b829cc07e1cf866797fda9324723",
    "GetLocalBusinessJsonLinkedData": "37c2e99b45c5a984ecf6a1e1f1846af0553d8a793f90ee6c4051a11013c40378",
    "GetBusinessHours": "ac44e39e0b2650fdc5564317c47a6469cbc99ecb0ac53cc24ad9e2ec85c51a28",
    "GetBusinessServiceTypes": "537ff5502261bc218302442dd4608d92d88a6a4ee3710cdd26c100603ee5edf1",
    "GetNotRecommendedReviewsProps": "1d6b1ca748ba8b7fb5bff2396255babeba8951d7a8d0c1ea72e9d825fe0b3cd4",
    "GetMapData": "98df21437b5529a0a207ec71e04716f0dc8cdaa3dd9eefd595c2319f0e90fe63",
    "GetStructuredBusinessListData": "c03b9df0fe02661bec0e944e02464dad6ce0df5dbb6442b931a52a9cc14966f0",
    "GetScrollablePhotosData": "07a983e9584ba3bfbabe9f51fe7a49894174069702847c1380398cca7ffcacf6",
    "GetCommunityAnswerBusinessSearch": "fb2bf7f6dc22a11a967c431e63a9e80d47aebb8ac2ee587e54eb170a6e448581",
    "GetBusinessOnTheMenuPopularXData": "224034b8c2649878fd0f68780d3843ac74ffcaf03144395c8bda6e077c021e92",
}
_POPULAR_MENU_MAX = 50
_SEARCH_MAX = 25

DEFAULT_BIZ_ATTRIBUTES: tuple[str, ...] = (
    "BusinessAcceptsCreditCards",
    "accepts_credit_cards",
    "BusinessAcceptsApplePay",
    "accepts_apple_pay",
    "BusinessAcceptsAndroidPay",
    "accepts_android_pay",
    "BusinessAcceptsBitcoin",
    "accepts_bitcoin",
    "BusinessParking",
    "WheelchairAccessible",
    "is_wheelchair_accessible",
    "GenderNeutralRestrooms",
    "OutdoorSeating",
    "HasPoolTable",
    "by_appointment_only",
    "ByAppointmentOnly",
    "caters",
    "Caters",
    "offers_contactless_delivery",
    "offers_military_discount",
    "DogsAllowed",
    "accepts_insurance",
    "AcceptsInsurance",
    "Corkage",
    "BYOBCorkage",
)

REVIEW_SORTS: tuple[str, ...] = (
    "RELEVANCE_DESC",
    "DATE_DESC",
    "DATE_ASC",
    "RATING_DESC",
    "RATING_ASC",
    "ELITE_DESC",
)


class YelpQueryError(RuntimeError):
    """Raised when Yelp rejects a persisted GraphQL query or returns errors."""

    def __init__(self, operation: str, errors: list[dict[str, Any]]):
        self.operation = operation
        self.errors = errors
        first = errors[0].get("message", "GraphQL error") if errors else "GraphQL error"
        super().__init__(f"Yelp {operation} failed: {first}")


def is_enc_biz_id(value: str | None) -> bool:
    """Return True if ``value`` matches Yelp's 22-character encoded business ID.

    Some URL aliases are also 22 characters (``taste-of-japan-chicago``). Those
    slugs are lowercase; a real ``encBizId`` keeps mixed case.
    """
    return (
        isinstance(value, str)
        and bool(_ENC_BIZ_ID_RE.fullmatch(value))
        and value != value.lower()
    )


def normalize_alias(value: str | None) -> str | None:
    """Extract and decode a Yelp business alias from a URL, path, or bare slug.

    Returns ``None`` for empty strings or non-Yelp URLs.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if "://" in text:
        parts = urlsplit(text)
        if parts.scheme not in ("https", "http") or parts.hostname not in _YELP_HOSTS:
            return None
        path = parts.path
    else:
        path = text
    if path.startswith("/biz/"):
        path = path[len("/biz/") :]
    elif path.startswith("biz/"):
        path = path[len("biz/") :]
    elif "/" in path:
        return None
    alias = unquote(path.split("?", 1)[0].split("#", 1)[0]).strip("/")
    if not alias or "/" in alias:
        return None
    return unicodedata.normalize("NFKC", alias)


def encode_cursor(offset: int) -> str:
    """Encode a pagination offset for ``GetBusinessReviewFeed.variables.after``."""
    if offset < 0:
        raise ValueError("offset must be non-negative")
    raw = json.dumps({"version": 1, "type": "offset", "offset": int(offset)}, separators=(",", ":"))
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")


def default_cache_path() -> Path:
    """Return the local ``encBizId`` pool file path."""
    override = os.environ.get("TABETAI_YELP_CACHE")
    if override:
        return Path(override)
    cache_root = os.environ.get("TABETAI_CACHE_DIR") or os.path.expanduser("~/.cache/tabetai")
    return Path(cache_root) / "yelp" / "enc_biz_ids.json"


class EncBizIdPool:
    """Local JSON cache mapping Yelp aliases (and URLs) to ``encBizId`` values.

    Writes are atomic (temp file + ``os.replace``) and thread-safe so repeated
    lookups reuse resolved IDs across runs without touching DataDome HTML pages.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None):
        self.path = Path(path) if path is not None else default_cache_path()
        self._lock = threading.Lock()
        self._loaded = False
        self._by_alias: dict[str, dict[str, Any]] = {}

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError):
            return
        entries = data.get("by_alias") if isinstance(data, dict) else None
        if not isinstance(entries, dict):
            return
        for alias, record in entries.items():
            norm = normalize_alias(alias)
            if not norm or not isinstance(record, dict):
                continue
            enc_id = record.get("encBizId")
            if is_enc_biz_id(enc_id):
                self._by_alias[norm] = {
                    "encBizId": enc_id,
                    "name": record.get("name") if isinstance(record.get("name"), str) else None,
                    "updated_at": record.get("updated_at"),
                }

    def _save(self) -> None:
        payload = {"schema": 1, "by_alias": self._by_alias}
        replace_file(self.path, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"))

    def get(self, alias_or_url: str) -> str | None:
        """Return the cached ``encBizId`` for a Yelp alias or URL, or ``None``."""
        norm = normalize_alias(alias_or_url)
        if not norm:
            return None
        with self._lock:
            self._load()
            entry = self._by_alias.get(norm)
            return entry["encBizId"] if entry else None

    def put(self, alias_or_url: str, enc_biz_id: str, *, name: str | None = None, persist: bool = True) -> bool:
        """Store an ``alias -> encBizId`` mapping if both values are valid."""
        norm = normalize_alias(alias_or_url)
        if not norm or not is_enc_biz_id(enc_biz_id):
            return False
        with self._lock:
            self._load()
            existing = self._by_alias.get(norm)
            record = {
                "encBizId": enc_biz_id,
                "name": name or (existing.get("name") if existing else None),
                "updated_at": int(time.time()),
            }
            changed = (
                existing is None
                or existing.get("encBizId") != record["encBizId"]
                or existing.get("name") != record["name"]
            )
            self._by_alias[norm] = record
            if persist and changed:
                self._save()
            return changed

    def resolve(self, value: str) -> str | None:
        """Accept either a raw ``encBizId`` or a cached Yelp alias/URL."""
        if is_enc_biz_id(value):
            return value
        return self.get(value)

    def harvest(self, payload: Any) -> int:
        """Extract any ``(alias, encid)`` business pairs from a GraphQL payload."""
        found: list[tuple[str, str, str | None]] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                enc = node.get("encid")
                alias = node.get("alias")
                if isinstance(enc, str) and isinstance(alias, str) and is_enc_biz_id(enc):
                    name = node.get("name") if isinstance(node.get("name"), str) else None
                    found.append((alias, enc, name))
                for val in node.values():
                    if isinstance(val, (dict, list)):
                        walk(val)
            elif isinstance(node, list):
                for item in node:
                    if isinstance(item, (dict, list)):
                        walk(item)

        walk(payload)
        if not found:
            return 0
        added = 0
        with self._lock:
            self._load()
            for alias, enc, name in found:
                norm = normalize_alias(alias)
                if not norm:
                    continue
                existing = self._by_alias.get(norm)
                if existing and existing.get("encBizId") == enc and (not name or existing.get("name") == name):
                    continue
                self._by_alias[norm] = {
                    "encBizId": enc,
                    "name": name or (existing.get("name") if existing else None),
                    "updated_at": int(time.time()),
                }
                added += 1
            if added:
                self._save()
        return added

    def size(self) -> int:
        with self._lock:
            self._load()
            return len(self._by_alias)


_DEFAULT_POOL = EncBizIdPool()


def _make_operation(operation_name: str, variables: dict[str, Any], *, document_id: str | None = None) -> dict[str, Any]:
    doc_id = document_id or DOCUMENTS.get(operation_name)
    if not doc_id:
        raise ValueError(f"Unknown Yelp GraphQL operation: {operation_name}")
    return {
        "operationName": operation_name,
        "variables": variables,
        "extensions": {"operationType": "query", "documentId": doc_id},
    }


def _page_trace_id() -> str:
    """Return a 32-hex trace id in the same shape as Yelp's ``traceparent``."""
    return secrets.token_hex(16)


def _gql_headers(
    operation_names: str,
    *,
    referer: str | None = None,
    origin: str | None = None,
    accept_language: str | None = None,
) -> dict[str, str]:
    """Return the GraphQL fetch headers observed on a signed-out Yelp page."""
    base = origin or ORIGIN
    return {
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": accept_language or _ACCEPT_LANGUAGE,
        "Content-Type": "application/json",
        "Origin": base,
        "Referer": referer or f"{base}/",
        "Sec-CH-UA": _SEC_CH_UA,
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"macOS"',
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "User-Agent": _USER_AGENT,
        "X-Apollo-Operation-Name": operation_names,
        "X-Yelp-Page-Trace-Id": _page_trace_id(),
    }


_default_open = reader("yelp", _MAX_BODY, compressed=True, keep={
    "/gql/batch": PAGE_S})  # one batch often holds opening hours beside its reviews


def _html_headers(*, locale: str | None = None, referer: str | None = None) -> dict[str, str]:
    host, accept_lang = locale_settings(locale)
    base = f"https://{host}"
    return {
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": accept_lang,
        "Referer": referer or f"{base}/",
        "User-Agent": _USER_AGENT,
    }


def fetch_html(
    url: str,
    *,
    locale: str | None = None,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    timeout: float = 20.0,
) -> str:
    """GET a public Yelp HTML page and return decoded text."""
    request = urllib.request.Request(url, headers=_html_headers(locale=locale, referer=url), method="GET")
    raw = send(request, timeout, opener or _default_open, "Yelp HTML", _MAX_BODY)
    return raw.decode("utf-8", "replace")


def gql_batch(
    operations: list[dict[str, Any]],
    *,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    raise_on_errors: bool = True,
    referer: str | None = None,
    locale: str | None = None,
) -> list[dict[str, Any]]:
    """Send a batch of persisted GraphQL queries to Yelp's GraphQL endpoint."""
    if not operations:
        raise ValueError("operations must not be empty")
    host, accept_lang = locale_settings(locale)
    base = f"https://{host}"
    gql_url = f"{base}/gql/batch"
    op_names = ",".join(op["operationName"] for op in operations)
    body = json.dumps(operations, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        gql_url,
        data=body,
        headers=_gql_headers(op_names, referer=referer, origin=base, accept_language=accept_lang),
        method="POST",
    )
    raw = send(request, timeout, opener or _default_open, "Yelp GraphQL", _MAX_BODY)
    results = json.loads(raw.decode("utf-8"))
    if not isinstance(results, list) or len(results) != len(operations):
        raise ValueError("Unexpected Yelp GraphQL batch response shape")
    if raise_on_errors:
        for op, item in zip(operations, results):
            if isinstance(item, dict) and item.get("errors"):
                raise YelpQueryError(op["operationName"], item["errors"])
    active_pool = pool if pool is not None else _DEFAULT_POOL
    active_pool.harvest(results)
    return results


def _biz_referer(alias: str | None) -> str:
    if alias:
        return f"{ORIGIN}/biz/{alias}"
    return REFERER


def resolve_enc_biz_id(
    value: str,
    *,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> str:
    """Return a 22-character ``encBizId`` for an id, alias, or Yelp business URL."""
    resolved = resolve_enc_biz_ids([value], opener=opener, pool=pool, timeout=timeout)
    return resolved[0]


def resolve_enc_biz_ids(
    values: list[str],
    *,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> list[str]:
    """Resolve each alias or URL to ``encBizId``, using the local pool first."""
    active_pool = pool if pool is not None else _DEFAULT_POOL
    resolved: list[str | None] = []
    pending: list[tuple[int, str]] = []
    for index, value in enumerate(values):
        if is_enc_biz_id(value):
            resolved.append(value)
            continue
        alias = normalize_alias(value)
        cached = active_pool.get(value) if alias else None
        if cached:
            resolved.append(cached)
            continue
        if not alias:
            raise KeyError(f"Cannot resolve Yelp encBizId from {value!r}")
        resolved.append(None)
        pending.append((index, alias))
    if pending:
        ops = [_make_operation("GetBizPageInternalLinksSdui", {"encBizId": alias}) for _, alias in pending]
        referer = _biz_referer(pending[0][1] if len(pending) == 1 else None)
        responses = gql_batch(ops, timeout=timeout, opener=opener, pool=active_pool, referer=referer)
        for (index, alias), item in zip(pending, responses):
            business = item.get("data", {}).get("business") if isinstance(item, dict) else None
            enc_id = business.get("encid") if isinstance(business, dict) else None
            if not is_enc_biz_id(enc_id):
                raise KeyError(f"Yelp did not return an encBizId for alias {alias!r}")
            active_pool.put(alias, enc_id)
            resolved[index] = enc_id
    missing = [values[i] for i, enc_id in enumerate(resolved) if not enc_id]
    if missing:
        raise KeyError(f"Yelp did not return an encBizId for {missing[0]!r}")
    return [enc_id for enc_id in resolved if enc_id]


def _require_enc_biz_id(
    value: str,
    pool: EncBizIdPool | None = None,
    *,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    timeout: float = 20.0,
) -> str:
    return resolve_enc_biz_id(value, opener=opener, pool=pool, timeout=timeout)


def search_businesses(
    find: str,
    near: str,
    *,
    first: int = 10,
    locale: str | None = None,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """List businesses for a keyword and place over ``genericBusinessSearch``.

    The public ``/search`` HTML and ``/search/snippet`` JSON answer DataDome
    with 403. This persisted query is the signed-out GraphQL listing the
    community answer box uses, and it returns name, id, photo and street.
    ``first`` is capped at 25, the largest page Yelp returned on 2026-12-28.
    """
    query = (find or "").strip()
    place = (near or "").strip()
    if not query or not place:
        return []
    count = max(1, min(int(first or 10), _SEARCH_MAX))
    op = _make_operation(
        "GetCommunityAnswerBusinessSearch",
        {"find": query, "near": place, "first": count},
    )
    result = gql_batch([op], timeout=timeout, opener=opener, pool=pool, locale=locale)[0]
    edges = ((result.get("data") or {}).get("genericBusinessSearch") or {}).get("edges") or []
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for edge in edges:
        business = ((edge or {}).get("node") or {}).get("business")
        if not isinstance(business, dict):
            continue
        enc_id = business.get("encid")
        if not is_enc_biz_id(enc_id) or enc_id in seen:
            continue
        seen.add(enc_id)
        rows.append(business)
    return rows


def suggest(
    prefix: str,
    location: str,
    *,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Query Yelp's ``GetSuggestions`` endpoint (returns aliases for business hits)."""
    op = _make_operation("GetSuggestions", {"capabilities": [], "prefix": prefix, "location": location})
    result = gql_batch([op], timeout=timeout, opener=opener, pool=pool)[0]
    suggestions = (
        result.get("data", {})
        .get("searchSuggestFrontend", {})
        .get("prefetchSuggestions", {})
        .get("suggestions", [])
    )
    items: list[dict[str, Any]] = []
    for row in suggestions:
        if not isinstance(row, dict):
            continue
        redirect = row.get("redirectUrl")
        alias = normalize_alias(redirect) if isinstance(redirect, str) and "/biz/" in redirect else None
        items.append(
            {
                "type": row.get("type"),
                "title": row.get("title"),
                "subtitle": row.get("subtitle"),
                "query": row.get("query"),
                "redirectUrl": redirect,
                "alias": alias,
            }
        )
    return items


def business_details(
    enc_biz_id_or_alias: str,
    *,
    include_jsonld: bool = True,
    include_hours: bool = True,
    include_services: bool = True,
    include_not_recommended: bool = True,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Fetch structured business details in a single batched GraphQL call."""
    enc_id = _require_enc_biz_id(enc_biz_id_or_alias, pool=pool, opener=opener, timeout=timeout)
    ops: list[dict[str, Any]] = []
    keys: list[str] = []
    if include_jsonld:
        keys.append("jsonld")
        ops.append(
            _make_operation(
                "GetLocalBusinessJsonLinkedData",
                {
                    "ReviewsPerPage": 10,
                    "skipUntranslatedFields": False,
                    "encBizId": enc_id,
                    "FetchVideoMetadata": True,
                    "MediaItemsLimit": 25,
                    "FetchVideoCarouselItems": False,
                    "VideoCarouselItemsLimit": 7,
                    "HasSelectedReview": False,
                    "SelectedReviewEncId": "",
                    "FetchAuthoritativeAttributes": True,
                    "bizAttributeAliases": list(DEFAULT_BIZ_ATTRIBUTES),
                    "FetchReviewSnippets": False,
                },
            )
        )
    if include_hours:
        keys.append("hours")
        ops.append(_make_operation("GetBusinessHours", {"BizEncId": enc_id}))
    if include_services:
        keys.append("services")
        ops.append(_make_operation("GetBusinessServiceTypes", {"businessId": enc_id}))
    if include_not_recommended:
        keys.append("not_recommended")
        ops.append(_make_operation("GetNotRecommendedReviewsProps", {"BizEncId": enc_id}))
    if not ops:
        raise ValueError("At least one detail section must be requested")
    responses = gql_batch(ops, timeout=timeout, opener=opener, pool=pool)
    return {
        "encBizId": enc_id,
        **{key: resp.get("data", {}).get("business") for key, resp in zip(keys, responses)},
    }


def business_list(
    enc_biz_ids: list[str],
    *,
    include_map: bool = True,
    locale: str | None = None,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Hydrate a batch of ``encBizId`` values into structured business cards."""
    resolved = resolve_enc_biz_ids(enc_biz_ids, opener=opener, pool=pool, timeout=timeout)
    if not resolved:
        return {"businesses": [], "map": []}
    ops = [
        _make_operation(
            "GetStructuredBusinessListData",
            {
                "FetchPhotosAndCaptions": False,
                "FetchLongFormAltText": False,
                "BizEncIds": resolved,
            },
        )
    ]
    if include_map:
        ops.append(_make_operation("GetMapData", {"BizEncIds": resolved}))
    responses = gql_batch(ops, timeout=timeout, opener=opener, pool=pool, locale=locale)
    return {
        "businesses": responses[0].get("data", {}).get("businesses", []),
        "map": responses[1].get("data", {}).get("businesses", []) if include_map else [],
    }


def business_hours(
    enc_biz_ids: list[str],
    *,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, dict[str, Any]]:
    """Opening hours of several businesses, ten to a batch: Yelp refuses a larger one.

    Keyed by encBizId. A business Yelp lists no hours for is simply absent."""
    ids = [i for i in dict.fromkeys(enc_biz_ids) if is_enc_biz_id(i)]
    chunks = [ids[start:start + 10] for start in range(0, len(ids), 10)]

    def ask(chunk):
        ops = [_make_operation("GetBusinessHours", {"BizEncId": i}) for i in chunk]
        return chunk, gql_batch(ops, timeout=timeout, opener=opener, pool=pool)

    found: dict[str, dict[str, Any]] = {}
    if not chunks:
        return found
    # The batches overlap; the host turn still spaces their starts.
    with ThreadPoolExecutor(max_workers=len(chunks)) as executor:
        for chunk, responses in executor.map(ask, chunks):
            for enc_id, resp in zip(chunk, responses):
                business = (resp.get("data") or {}).get("business")
                if isinstance(business, dict) and business.get("operationHours"):
                    found[enc_id] = business
    return found


def scrollable_photos(
    enc_biz_ids: list[str],
    *,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch scrollable business photos keyed by ``encBizId``."""
    resolved = resolve_enc_biz_ids(enc_biz_ids, opener=opener, pool=pool, timeout=timeout)
    if not resolved:
        return {}
    op = _make_operation(
        "GetScrollablePhotosData",
        {
            "ScrollablePhotoOrder": "status_quo",
            "BizEncIds": resolved,
            "SearchDescription": "",
            "SearchRequestId": "",
        },
    )
    result = gql_batch([op], timeout=timeout, opener=opener, pool=pool)[0]
    by_id: dict[str, list[dict[str, Any]]] = {}
    for biz in result.get("data", {}).get("businesses") or []:
        if not isinstance(biz, dict) or not biz.get("encid"):
            continue
        photos = (biz.get("media") or {}).get("scrollablePhotos") or []
        by_id[biz["encid"]] = [p for p in photos if isinstance(p, dict)]
    return by_id


def reviews(
    enc_biz_id_or_alias: str,
    *,
    offset: int = 0,
    per_page: int = 10,
    sort_by: str = "RELEVANCE_DESC",
    ratings: tuple[int, ...] = (5, 4, 3, 2, 1),
    query_text: str = "",
    translate_language_code: str = "en",
    is_translating: bool = False,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Fetch one page of full Yelp reviews for a business."""
    if sort_by not in REVIEW_SORTS:
        raise ValueError(f"Unsupported sort_by: {sort_by!r}")
    if per_page < 1 or per_page > 50:
        raise ValueError("per_page must be between 1 and 50")
    enc_id = _require_enc_biz_id(enc_biz_id_or_alias, pool=pool, opener=opener, timeout=timeout)
    variables = {
        "eliteAllStarSourceFlow": "biz_page_review_feed",
        "fetchMediaReviewContent": False,
        "photoSize": "SQUARE_348",
        "encBizId": enc_id,
        "reviewsPerPage": int(per_page),
        "selectedReviewEncId": "",
        "hasSelectedReview": False,
        "sortBy": sort_by,
        "ratings": list(ratings),
        "queryText": query_text,
        "isSearching": bool(query_text),
        "after": encode_cursor(offset),
        "isTranslating": bool(is_translating),
        "translateLanguageCode": translate_language_code,
        "reactionsSourceFlow": "businessPageReviewSection",
        "guv": "",
        "minConfidenceLevel": "HIGH_CONFIDENCE",
        "highlightType": "",
        "highlightIdentifier": "",
        "isHighlighting": False,
    }
    op = _make_operation("GetBusinessReviewFeed", variables)
    result = gql_batch([op], timeout=timeout, opener=opener, pool=pool)[0]
    business = result.get("data", {}).get("business") or {}
    feed = business.get("reviews") or {}
    edges = feed.get("edges") or []
    return {
        "encBizId": enc_id,
        "alias": business.get("alias"),
        "name": business.get("name"),
        "rating": business.get("rating"),
        "reviewCount": business.get("reviewCount"),
        "reviewCountsByRating": business.get("reviewCountsByRating"),
        "reviewCountsByLanguage": business.get("reviewCountsByLanguage"),
        "totalCount": feed.get("totalCount"),
        "pageInfo": feed.get("pageInfo") or {},
        "reviews": [edge.get("node") for edge in edges if isinstance(edge, dict) and isinstance(edge.get("node"), dict)],
    }


def all_reviews(
    enc_biz_id_or_alias: str,
    *,
    per_page: int = 20,
    max_pages: int | None = None,
    sort_by: str = "RELEVANCE_DESC",
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Fetch paginated Yelp reviews until ``hasNextPage`` is false or ``max_pages`` is hit."""
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be positive")
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    offset = 0
    page = 0
    summary: dict[str, Any] = {}
    while max_pages is None or page < max_pages:
        chunk = reviews(
            enc_biz_id_or_alias,
            offset=offset,
            per_page=per_page,
            sort_by=sort_by,
            opener=opener,
            pool=pool,
            timeout=timeout,
        )
        if not summary:
            summary = {k: v for k, v in chunk.items() if k not in ("reviews", "pageInfo")}
        batch = chunk["reviews"]
        for node in batch:
            node_id = node.get("encid")
            if isinstance(node_id, str) and node_id in seen_ids:
                continue
            if isinstance(node_id, str):
                seen_ids.add(node_id)
            collected.append(node)
        page += 1
        page_info = chunk.get("pageInfo") or {}
        if not batch or not page_info.get("hasNextPage"):
            break
        offset += len(batch)
    return {**summary, "pagesFetched": page, "reviews": collected}


def menu_url(alias: str, locale: str | None = None) -> str:
    """Return the public Yelp menu page for a business alias."""
    host, _ = locale_settings(locale)
    return f"https://{host}/menu/{alias}"


def _localized_menu_url(url: str | None, locale: str | None, *, alias: str | None = None) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    allowed_hosts = _YELP_HOSTS | {host for host, _ in _LOCALE_SETTINGS.values()}
    if parts.netloc and (parts.hostname not in allowed_hosts or parts.scheme not in ("http", "https", "") or parts.username is not None):
        return None
    if parts.scheme and not parts.netloc:
        return None
    match = re.fullmatch(r"/menu/([^/]+)/?", parts.path)
    if not match:
        return None
    path_alias = normalize_alias(match.group(1))
    if not path_alias or path_alias in (".", "..") or alias and path_alias != normalize_alias(alias):
        return None
    host, _ = locale_settings(locale)
    return urlunsplit(("https", host, parts.path, "", ""))


def _offer_fields(offer):
    from tabetai.domain.menu_fields import _is, _price_fields, _words
    if not _is(offer, None, "Offer", "AggregateOffer"):
        return {}
    detail = _price_fields(offer.get("price"), offer.get("priceCurrency"))
    if not detail and _is(offer, "AggregateOffer"):
        # A schema AggregateOffer expressly provides bounds, not one exact
        # price. Never flatten the lower end into an exact amount.
        from decimal import Decimal
        def number(value):
            text = str(value).strip()
            return text if len(text) <= 150 and not isinstance(value, bool) and re.fullmatch(r"\d+(?:\.\d+)?", text) else None
        low, high = number(offer.get("lowPrice")), number(offer.get("highPrice"))
        if low and high and Decimal(low) <= Decimal(high):
            detail = {**_price_fields(f"{low}–{high}", offer.get("priceCurrency")),
                      "price_min": low, "price_max": high}
        elif (low is None) != (high is None):
            bound = low or high
            detail = _price_fields(bound, offer.get("priceCurrency"))
            if detail:
                detail["price_text"] = ("From " if low else "Up to ") + detail["price_text"]
                detail["price_min" if low else "price_max"] = bound
                detail["price_qualifier"] = "minimum" if low else "maximum"
    if name := _words(offer.get("name")):
        detail["name"] = name
    return detail


def _offer_display(fields):
    raw = fields.get("price_original")
    # Preserve Yelp's historical USD exact-amount display, without adding a
    # dollar sign to ranges, bounds, market price or arbitrary qualifiers.
    if fields.get("currency") == "USD" and raw and not fields.get("price_min") and not fields.get("price_max"):
        if re.fullmatch(r"\$?\d[\d,.]*", raw):
            return raw if raw.startswith("$") else "$" + raw
    return fields.get("price_text")


def _menu_item(
    name: str,
    *,
    description: str | None = None,
    price: str | None = None,
    currency: str | None = None,
    section: str | None = None,
    url: str | None = None,
    photo_url: str | None = None,
) -> dict[str, Any]:
    item = {
        "name": name,
        "desc": description,
        "summary": description,
        "price": price,
        "price_text": price,
        "currency": currency,
        "section": section,
        "url": url,
        "photo_url": photo_url,
    }
    return {key: value for key, value in item.items() if value not in (None, "")}


def _walk_menu_sections(sections: Any, *, base_url: str, path: list[str], by_id=None, seen=None) -> list[dict[str, Any]]:
    from tabetai.domain.menu_fields import _is, _source_notes
    items: list[dict[str, Any]] = []
    by_id = by_id or {}
    seen = set() if seen is None else seen
    for section in sections if isinstance(sections, list) else [sections]:
        if not isinstance(section, dict):
            continue
        section = by_id.get(section.get("@id"), section)
        if id(section) in seen:
            continue
        seen.add(id(section))
        name = section.get("name") if isinstance(section.get("name"), str) else None
        here = path + ([name] if name else [])
        entries = section.get("hasMenuItem")
        for entry in entries if isinstance(entries, list) else [entries]:
            if not isinstance(entry, dict):
                continue
            entry = by_id.get(entry.get("@id"), entry)
            if not _is(entry, None, "MenuItem"):
                continue
            dish = entry.get("name")
            if not isinstance(dish, str) or not dish.strip():
                continue
            offers = entry.get("offers")
            variants = []
            for offer in offers if isinstance(offers, list) else [offers]:
                if not isinstance(offer, dict):
                    continue
                offer = by_id.get(offer.get("@id"), offer)
                if detail := _offer_fields(offer):
                    variants.append(detail)
            single = variants[0] if len(variants) == 1 and not variants[0].get("name") else {}
            price, currency = _offer_display(single), single.get("currency")
            href = entry.get("url") if isinstance(entry.get("url"), str) else None
            row = _menu_item(
                dish.strip(),
                description=entry.get("description") if isinstance(entry.get("description"), str) else None,
                price=price,
                currency=currency,
                section=" / ".join(here) if here else None,
                url=urljoin(base_url, href) if href else None,
            )
            row["source_url"] = base_url
            if variants and not single:
                row["variations"] = variants
            elif single:
                row.update({key: value for key, value in single.items() if key not in ("price_text", "currency")})
            if notes := _source_notes(entry):
                row["notes"] = notes
            if isinstance(section.get("description"), str) and section["description"].strip():
                row["section_note"] = section["description"].strip()
            row["name_original"] = dish.strip()
            items.append(row)
        items.extend(_walk_menu_sections(section.get("hasMenuSection"), base_url=base_url, path=here, by_id=by_id, seen=seen))
    return items


def parse_menu_html(html: str, *, base_url: str = ORIGIN) -> list[dict[str, Any]]:
    """Read every schema.org Menu item from a public Yelp menu page."""
    if not isinstance(html, str) or not html:
        return []
    items = []
    seen = set()
    for raw in re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.I | re.S):
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        nodes = payload if isinstance(payload, list) else [payload]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            parts = [node, *(graph if isinstance(graph, list) else [])]
            by_id = {item["@id"]: item for item in parts if isinstance(item, dict) and isinstance(item.get("@id"), str)}
            from tabetai.domain.menu_fields import _is, source_row_key
            for book in parts:
                if not isinstance(book, dict) or not _is(book, "Menu"):
                    continue
                # A Menu may carry items directly as well as named sections.
                name = book.get("name")
                root = {k: book.get(k) for k in ("hasMenuItem", "hasMenuSection")}
                for item in _walk_menu_sections(root, base_url=base_url, path=[], by_id=by_id):
                    if isinstance(name, str) and name:
                        item["menu"] = name
                    key = source_row_key(item)
                    if key not in seen:
                        seen.add(key)
                        items.append(item)
    return items


def on_the_menu(
    enc_biz_id_or_alias: str,
    *,
    locale: str | None = None,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Read Yelp's menu links and popular dishes for one business."""
    enc_id = _require_enc_biz_id(enc_biz_id_or_alias, pool=pool, opener=opener, timeout=timeout)
    op = _make_operation(
        "GetBusinessOnTheMenuPopularXData",
        {"BizEncId": enc_id, "MaxPopularDishes": _POPULAR_MENU_MAX},
    )
    result = gql_batch([op], timeout=timeout, opener=opener, pool=pool, locale=locale)[0]
    data = result.get("data") if isinstance(result, dict) else {}
    business = data.get("business") if isinstance(data, dict) else {}
    carousel = ((data.get("popularX") or {}).get("carousel") if isinstance(data, dict) else {}) or {}
    return {
        "encBizId": enc_id,
        "alias": business.get("alias") if isinstance(business, dict) else None,
        "yelp_menu_url": ((business.get("yelpMenu") or {}).get("url") if isinstance(business, dict) else None),
        "official_menu_url": (
            ((business.get("externalResources") or {}).get("menu") or {}).get("url")
            if isinstance(business, dict) else None
        ),
        "popular": [row for row in carousel.get("entities") or [] if isinstance(row, dict)],
        "popular_title": carousel.get("title") if isinstance(carousel, dict) else None,
    }


def _popular_items(rows: list[dict[str, Any]], *, base_url: str | None) -> list[dict[str, Any]]:
    items = []
    for row in rows:
        name = row.get("displayName")
        if not isinstance(name, str) or not name.strip():
            continue
        photo = ((row.get("primaryPhoto") or {}).get("photoUrl") or {}).get("url")
        ident = row.get("identifier") if isinstance(row.get("identifier"), str) else None
        href = f"{base_url.rstrip('/')}/{ident}" if base_url and ident else None
        price = row.get("priceString") if isinstance(row.get("priceString"), str) else None
        items.append(_menu_item(
            name.strip(),
            price=price,
            url=href,
            photo_url=photo if isinstance(photo, str) else None,
        ))
    return items


def restaurant_menu(
    enc_biz_id_or_alias: str,
    *,
    locale: str | None = None,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
    pool: EncBizIdPool | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Return the full Yelp menu when the public page exists, else popular dishes."""
    listing = on_the_menu(
        enc_biz_id_or_alias, locale=locale, opener=opener, pool=pool, timeout=timeout
    )
    alias = listing.get("alias") if isinstance(listing.get("alias"), str) else normalize_alias(enc_biz_id_or_alias)
    page_url = _localized_menu_url(listing.get("yelp_menu_url"), locale, alias=alias)
    if not page_url and alias:
        page_url = menu_url(alias, locale)
    items: list[dict[str, Any]] = []
    source = None
    if page_url:
        try:
            html = fetch_html(page_url, locale=locale, opener=opener, timeout=timeout)
            items = parse_menu_html(html, base_url=page_url)
            if items:
                source = "yelp_menu"
        except (OSError, ValueError):
            items = []
    if not items:
        items = _popular_items(listing.get("popular") or [], base_url=page_url)
        source = "popular_dishes" if items else None
    official = listing.get("official_menu_url")
    return {
        "encBizId": listing["encBizId"],
        "alias": alias,
        "menu": items,
        "dishes": items,
        "menu_url": page_url if source == "yelp_menu" else None,
        "official_menu_url": official if isinstance(official, str) and official else None,
        "menu_status": "loaded" if source == "yelp_menu" else "partial" if items or official else "unavailable",
        "menu_scope": "provider_menu" if source == "yelp_menu" else "dish_hints" if items else "menu_link" if official else "unavailable",
        "menu_hints_only": source == "popular_dishes",
        "menu_source": source,
        "_menus_deferred": False,
    }
