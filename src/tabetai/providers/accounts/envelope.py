"""Structured browser-envelope sync (data-sync v2, no cookies).

Why this exists: the Muse host exposes no cookie handoff
(checked 2026-12-22 against the host browser/privacy docs), and its
browser planner has no in-page JS evaluation, so a same-origin
``fetch(credentials:'include')`` oracle is not available either. The
cookie therefore stays in the browser. What can improve over piping
raw ``innerText`` is *what the browser hands back*: one JSON envelope
per browser task carrying, per page, the final URL, title, visible
text, links (text + href -- innerText loses hrefs, which broke
pagination and visited-list discovery), and optional table/list rows
(cell arrays, parsed before free text).

The envelope is untrusted input. This module validates it before any
parser sees it: the platform's own hosts only, HTTPS only, page/size caps,
purpose tagging, login-redirect detection, de-duplication. Unknown
fields (including anything cookie/token/password-shaped) are dropped,
never echoed. The raw envelope is never stored or logged; callers
report only counts/booleans derived here.
"""
import hashlib
import json
import re
from urllib.parse import urljoin, urlparse

ALLOWED_HOSTS = ("tabelog.com", "s.tabelog.com", "yoyaku.tabelog.com")
MAX_ENVELOPE_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_LINKS_PER_PAGE = 500
MAX_ROWS_PER_PAGE = 500
MAX_CELLS_PER_ROW = 20
MAX_CELL_CHARS = 500
# Pages the CLI will accept per purpose. History pagination is capped
# at 5 (same cap as the plain-HTTP fetcher); points is one page, two
# tolerated for a balance + history split.
PAGE_LIMITS = {"history": 5, "visited-list": 5, "points": 2,
               "login-state": 1}
MAX_TOTAL_PAGES = 7  # history(5) + points(2) in one combined envelope

LOGIN_PATH_MARKERS = ("/account/login", "/account/temp_login",
                      "/login", "/sign_in", "/oidclogin", "mail-auth", "verification")
LOGGED_OUT_MARKERS = ("無料会員登録・ログイン", "無料会員登録",
                      "ログインしてください")
LOGGED_IN_MARKERS = ("マイページ", "ログアウト", "予約一覧", "行った",
                     "保有Vポイント", "Vポイント履歴")
NEXT_LINK_TEXTS = ("次へ", "次のページ", "»", "›", "next")
HISTORY_LINK_WORDS = ("予約履歴", "予約確認", "来店履歴", "予約・来店",
                      "予約一覧")
VISITED_LINK_WORDS = ("行った", "visited_restaurants", "来店した")
POINTS_PATH_WORDS = ("tpoint", "vpoint", "point")
HISTORY_PATH_WORDS = ("booking", "mypage", "reviewer", "visited",
                      "reservation", "history", "yoyaku")


class EnvelopeError(ValueError):
    """Validation failure with a stable machine-readable code.

    Messages never echo envelope content (URLs may carry tokens,
    text is account data)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _clean_str(value, cap):
    if not isinstance(value, str):
        return ""
    return value.strip()[:cap]


def _page_purpose(page):
    purpose = page.get("purpose")
    return purpose if purpose in PAGE_LIMITS else None


def _allowed(host, hosts):
    """A listed host, or a subdomain of one written with a leading dot."""
    return bool(host) and any(
        host == h.lstrip(".") or h.startswith(".") and host.endswith(h)
        for h in hosts)


def _normalize_links(raw_links, base_url, hosts=ALLOWED_HOSTS):
    links, dropped, seen = [], 0, set()
    if not isinstance(raw_links, list):
        return links, dropped
    for item in raw_links[:MAX_LINKS_PER_PAGE * 2]:
        if isinstance(item, dict):
            href = item.get("href") or item.get("url") or ""
            text = _clean_str(item.get("text"), 200)
            rel = _clean_str(item.get("rel"), 50)
        elif isinstance(item, str):
            href, text, rel = item, "", ""
        else:
            dropped += 1
            continue
        if not isinstance(href, str) or not href.strip():
            dropped += 1
            continue
        url = urljoin(base_url, href.strip())
        parsed = urlparse(url)
        if parsed.scheme != "https" or not _allowed(parsed.hostname, hosts):
            dropped += 1
            continue
        if url in seen:
            continue
        seen.add(url)
        links.append({"text": text, "href": url, "rel": rel})
        if len(links) >= MAX_LINKS_PER_PAGE:
            break
    return links, dropped


def _normalize_rows(raw_rows):
    rows, seen = [], set()
    if not isinstance(raw_rows, list):
        return rows
    for item in raw_rows[:MAX_ROWS_PER_PAGE * 2]:
        if isinstance(item, dict):
            cells = item.get("cells") or list(item.values())
        elif isinstance(item, list):
            cells = item
        elif isinstance(item, str):
            cells = [item]
        else:
            continue
        cells = [_clean_str(c, MAX_CELL_CHARS) for c in cells
                 [:MAX_CELLS_PER_ROW]]
        cells = [c for c in cells if c]
        if not cells:
            continue
        key = tuple(cells)
        if key in seen:
            continue
        seen.add(key)
        rows.append(cells)
        if len(rows) >= MAX_ROWS_PER_PAGE:
            break
    return rows


def _extract_pages(data):
    """Accept the envelope shapes the planner documents, nothing else."""
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        raise EnvelopeError("envelope_invalid_shape")
    if isinstance(data.get("pages"), list):
        pages = []
        for page in data["pages"]:
            if isinstance(page, dict) and "purpose" not in page \
                    and data.get("purpose") in PAGE_LIMITS:
                page = {**page, "purpose": data["purpose"]}
            pages.append(page)
        return pages
    if isinstance(data.get("envelopes"), list):
        pages = []
        for env in data["envelopes"]:
            pages.extend(_extract_pages(env))
        return pages
    if "final_url" in data or "visible_text" in data:
        return [data]
    raise EnvelopeError("envelope_invalid_shape")


def parse_envelope(raw, purpose, hosts=ALLOWED_HOSTS):
    """Validate + normalize one envelope for ``purpose``.

    ``hosts`` are the platform's own; the default is Tabelog's.

    Returns ``{"pages": [...], "meta": {...}}`` with only the pages
    relevant to the purpose (untagged pages count as relevant, so a
    single-purpose envelope needs no tags; tagged pages for the other
    purpose in a combined envelope are skipped, not an error).
    Raises EnvelopeError with a stable code on any violation.
    """
    if purpose not in PAGE_LIMITS:
        raise EnvelopeError("envelope_unknown_purpose")
    if raw is None:
        raise EnvelopeError("envelope_empty")
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_ENVELOPE_BYTES:
            raise EnvelopeError("envelope_too_large")
        raw = raw.decode("utf-8", "ignore")
    if len(raw.encode("utf-8", "ignore")) > MAX_ENVELOPE_BYTES:
        raise EnvelopeError("envelope_too_large")
    if not raw.strip():
        raise EnvelopeError("envelope_empty")
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise EnvelopeError("envelope_invalid_json") from None
    raw_pages = _extract_pages(data)
    if not raw_pages:
        raise EnvelopeError("envelope_empty")
    if len(raw_pages) > MAX_TOTAL_PAGES:
        raise EnvelopeError("envelope_too_many_pages")

    pages, seen_pages = [], set()
    duplicates = dropped_links = skipped_other_purpose = 0
    for item in raw_pages:
        if not isinstance(item, dict):
            raise EnvelopeError("envelope_invalid_page")
        page_purpose = _page_purpose(item)
        if page_purpose and page_purpose != purpose \
                and not (purpose in ("history", "visited-list")
                         and page_purpose in ("history", "visited-list")):
            skipped_other_purpose += 1
            continue
        final_url = item.get("final_url") or item.get("url") or ""
        if not isinstance(final_url, str) or not final_url.strip():
            raise EnvelopeError("envelope_missing_final_url")
        parsed = urlparse(final_url.strip())
        if parsed.scheme != "https" \
                or not _allowed(parsed.hostname, hosts):
            raise EnvelopeError("envelope_host_rejected")
        text = item.get("visible_text")
        if text is None:
            text = item.get("text") or ""
        if not isinstance(text, str):
            raise EnvelopeError("envelope_invalid_page")
        truncated = len(text) > MAX_TEXT_CHARS
        text = text[:MAX_TEXT_CHARS]
        links, dropped = _normalize_links(item.get("links"),
                                          final_url.strip(), hosts)
        dropped_links += dropped
        rows = _normalize_rows(item.get("rows"))
        digest = hashlib.sha256(
            (final_url.strip() + "\n" + text).encode("utf-8", "ignore")
        ).hexdigest()
        if digest in seen_pages:
            duplicates += 1
            continue
        seen_pages.add(digest)
        pages.append({
            "final_url": final_url.strip(),
            "title": _clean_str(item.get("title"), 300),
            "visible_text": text,
            "text_truncated": truncated,
            "links": links,
            "rows": rows,
            "purpose": page_purpose or purpose,
        })

    if not pages:
        raise EnvelopeError("envelope_no_pages_for_purpose")
    if len(pages) > PAGE_LIMITS[purpose]:
        raise EnvelopeError("envelope_too_many_pages")

    login_required = any(page_looks_logged_out(p) for p in pages) \
        and not any(page_looks_logged_in(p) for p in pages)
    meta = {
        "transport": "envelope",
        "pages_received": len(raw_pages),
        "pages_used": len(pages),
        "duplicates_removed": duplicates,
        "skipped_other_purpose": skipped_other_purpose,
        "links_found": sum(len(p["links"]) for p in pages),
        "dropped_links": dropped_links,
        "rows_found": sum(len(p["rows"]) for p in pages),
        "login_required": login_required,
        "has_next_page": next_page_url(pages) is not None,
        "visited_list_discovered": find_link(pages, VISITED_LINK_WORDS)
        is not None,
        "history_link_discovered": find_link(pages, HISTORY_LINK_WORDS)
        is not None,
        "path_unverified": not any(_path_matches_purpose(p, purpose)
                                   for p in pages),
        "raw_envelope_stored": False,
    }
    return {"pages": pages, "meta": meta}


def _path_matches_purpose(page, purpose):
    path = urlparse(page["final_url"]).path.lower()
    words = POINTS_PATH_WORDS if purpose == "points" \
        else HISTORY_PATH_WORDS
    return any(w in path for w in words)


def page_looks_logged_out(page):
    path = urlparse(page["final_url"]).path.lower()
    if any(m in path for m in LOGIN_PATH_MARKERS):
        return True
    text = page["visible_text"]
    return any(m in text for m in LOGGED_OUT_MARKERS) \
        and not any(m in text for m in LOGGED_IN_MARKERS)


def page_looks_logged_in(page):
    text = page["visible_text"]
    return any(m in text for m in LOGGED_IN_MARKERS)


def find_link(pages, words):
    """First Tabelog href whose text or href mentions a word.

    Internal use only (following links inside the browser task);
    hrefs can carry reviewer ids, so callers must not print them."""
    for page in pages:
        for link in page["links"]:
            haystack = (link["text"] + " " + link["href"]).lower()
            if any(w.lower() in haystack for w in words):
                return link["href"]
    return None


def next_page_url(pages):
    for page in pages:
        for link in page["links"]:
            if link["text"].strip() in NEXT_LINK_TEXTS \
                    or link.get("rel") == "next":
                # Only a next link that was not already fetched counts
                # as "more pages available".
                if link["href"] not in {p["final_url"] for p in pages}:
                    return link["href"]
    return None


def envelope_input(args, stdin=None):
    """Read --envelope-stdin once, in memory; else None."""
    if not getattr(args, "envelope_stdin", False):
        return None
    import sys
    return (stdin if stdin is not None else sys.stdin).read()


def public_meta(meta):
    """Envelope meta safe to print: counts/booleans, never URLs/text."""
    keys = ("transport", "pages_received", "pages_used",
            "duplicates_removed", "skipped_other_purpose", "links_found",
            "dropped_links", "rows_found", "has_next_page",
            "visited_list_discovered", "history_link_discovered",
            "path_unverified", "raw_envelope_stored")
    return {k: meta[k] for k in keys if k in meta}
