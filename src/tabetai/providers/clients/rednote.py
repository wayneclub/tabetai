"""Pure-HTTP client for reading public RedNote (Xiaohongshu) note pages.

Uses ``curl_cffi`` (already listed in ``requirements.txt``) with a Chrome TLS
fingerprint to read ``window.__INITIAL_STATE__.note.noteDetailMap`` directly
from ``https://www.rednote.com/discovery/item/<id>`` pages:

- SEO-public / Google-indexed notes load over pure HTTP with no login and no
  ``xsec_token``.
- Non-SEO notes load over pure HTTP when the original URL includes its
  ``xsec_token``.
- Notes that redirect to ``/login`` or ``/404`` return ``None`` cleanly without
  bypassing any access control or storing credentials/cookies.

Paced via Tabetai's shared per-host spacing (``paced.py``) and bounded with a
per-batch cap and worker count.
"""

from __future__ import annotations

import html as html_lib
import json
import re
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Callable

from tabetai.domain.social_notes import (
    DEFAULT_MAX_NOTES,
    MIN_NOTES,
    RECENT_DAYS,
    clean_note_url,
    extract_note_id,
    parse_like_count,
    parse_note_date,
    select_notes,
)
from tabetai.providers.transport import cooldown, paced

_INITIAL_STATE_RE = re.compile(r"window\.__INITIAL_STATE__=(.*?)</script>", re.S)
# Only replace JS undefined values in JSON value positions, never inside quoted text.
_UNDEFINED_RE = re.compile(r"(?<=[:\[,])\s*undefined\b")
_NEW_SET_RE = re.compile(r"new Set\(\[[^\]]*\]\)")
_META_OG_TITLE_RE = re.compile(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', re.I)
_META_DESC_RE = re.compile(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', re.I)
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_TOPIC_TAG_RE = re.compile(r"#([^#\n\[\]]+)\[话题\]#")
_REDNOTE_LINK_RE = re.compile(
    r"rednote\.com/(?:zh/|en/)?(?:discovery/item|explore)/([0-9a-fA-F]{24})"
)
_GENERIC_TITLES = frozenset({
    "rednote (小红书) - global lifestyle hub",
    "rednote（小红书）- 全球生活方式社区",
    "rednote",
    "小红书",
})

DEFAULT_TIMEOUT_S = 15
DEFAULT_WORKERS = 4
_PROVIDER = "rednote"
_NOTE_HOSTS = ("www.rednote.com", "rednote.com", "www.xiaohongshu.com", "xiaohongshu.com")
_YAHOO_SEARCH_URL = "https://search.yahoo.co.jp/search"
_THREAD_LOCAL = threading.local()


def _session():
    """Return a thread-local ``curl_cffi`` session to reuse TLS connections."""
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        from curl_cffi import requests  # already in requirements.txt

        session = requests.Session(impersonate="chrome")
        _THREAD_LOCAL.session = session
    return session


def _clean_body(text: str) -> str:
    """Collapse stray tabs, RedNote ``[话题]#`` wrappers, and excessive blank lines."""
    cleaned = _TOPIC_TAG_RE.sub(r"#\1", (text or "").replace("\r\n", "\n"))
    lines = [line.replace("\t", " ").strip() for line in cleaned.split("\n")]
    return _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def _fetch_html(url: str, *, timeout: int = DEFAULT_TIMEOUT_S) -> tuple[int, str, str]:
    """Fetch a public RedNote note page via ``curl_cffi`` under shared host pacing."""
    with paced.turn(url, _PROVIDER):
        resp = _session().get(url, timeout=timeout, allow_redirects=True)
    status = int(resp.status_code)
    if status == 429 and not cooldown.Cooldown(_PROVIDER).remaining():
        retry_after = resp.headers.get("Retry-After")
        try:
            wait_s = int(retry_after) if retry_after else None
        except ValueError:
            wait_s = None
        cooldown.Cooldown(_PROVIDER).start(wait_s)
    elif status in (401, 403):
        cooldown.Cooldown(_PROVIDER).refuse()
    return status, str(resp.url), str(resp.text)


def _extract_initial_state(html: str) -> dict | None:
    """Parse ``window.__INITIAL_STATE__`` JSON safely from RedNote HTML."""
    m = _INITIAL_STATE_RE.search(html or "")
    if not m:
        return None
    raw = m.group(1).strip().rstrip(";")
    raw = _UNDEFINED_RE.sub("null", raw)
    raw = _NEW_SET_RE.sub("[]", raw)
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def parse_note_html(
    html: str,
    *,
    requested_url: str = "",
    final_url: str = "",
    today: date | None = None,
) -> dict | None:
    """Parse a RedNote note detail HTML page into a normalized note dict.

    Returns ``None`` if the page redirected to ``/login`` or ``/404`` or does
    not contain a note payload.
    """
    check_url = (final_url or requested_url or "").lower()
    if "/login" in check_url or "/404" in check_url:
        return None

    note_id = extract_note_id(final_url) or extract_note_id(requested_url)
    state = _extract_initial_state(html)
    note: dict | None = None

    if state:
        note_map = ((state.get("note") or {}).get("noteDetailMap")) or {}
        if isinstance(note_map, dict):
            if note_id and note_id in note_map and isinstance(note_map[note_id], dict):
                note = note_map[note_id].get("note")
            else:
                for key, val in note_map.items():
                    if key and key != "null" and isinstance(val, dict) and isinstance(val.get("note"), dict):
                        note = val["note"]
                        if not note_id:
                            note_id = extract_note_id(str(key)) or extract_note_id(str(note.get("noteId") or ""))
                        break

    if isinstance(note, dict) and (note.get("title") or note.get("desc")):
        interact = note.get("interactInfo") if isinstance(note.get("interactInfo"), dict) else {}
        tags = note.get("tagList") if isinstance(note.get("tagList"), list) else []
        hashtags = [
            str(t.get("name") or "").strip().lstrip("#")
            for t in tags
            if isinstance(t, dict) and str(t.get("name") or "").strip()
        ]
        raw_time = note.get("lastUpdateTime") or note.get("time")
        parsed_date = parse_note_date(raw_time, today=today)
        resolved_id = note_id or extract_note_id(str(note.get("noteId") or ""))
        canonical = clean_note_url(resolved_id) if resolved_id else clean_note_url(requested_url)
        if not resolved_id or not canonical:
            return None
        return {
            "note_id": resolved_id,
            "url": canonical,
            "source_url": requested_url or canonical,
            "title": str(note.get("title") or "").strip(),
            "body": _clean_body(str(note.get("desc") or "")),
            "date": parsed_date.isoformat() if parsed_date else "",
            "date_text": parsed_date.isoformat() if parsed_date else "",
            "likes": parse_like_count(interact.get("likedCount")),
            "collects": parse_like_count(interact.get("collectedCount")),
            "comments": parse_like_count(interact.get("commentCount")),
            "shares": parse_like_count(interact.get("shareCount")),
            "hashtags": hashtags,
            "user_nickname": str(((note.get("user") or {}) if isinstance(note.get("user"), dict) else {}).get("nickname") or "").strip(),
        }

    # Fallback: minimal Open Graph metadata when __INITIAL_STATE__ is absent.
    og_title = _META_OG_TITLE_RE.search(html or "")
    meta_desc = _META_DESC_RE.search(html or "")
    canonical = clean_note_url(note_id or requested_url)
    if note_id and canonical and (og_title or meta_desc):
        title = html_lib.unescape(og_title.group(1) if og_title else "").strip()
        for suffix in (" - rednote", " - 小红书"):
            if title.endswith(suffix):
                title = title[: -len(suffix)].strip()
        if title.casefold() in _GENERIC_TITLES:
            return None
        body = _clean_body(html_lib.unescape(meta_desc.group(1) if meta_desc else ""))
        if title or body:
            return {
                "note_id": note_id,
                "url": canonical,
                "source_url": requested_url or canonical,
                "title": title,
                "body": body,
                "date": "",
                "date_text": "",
                "likes": 0,
                "collects": 0,
                "comments": 0,
                "shares": 0,
                "hashtags": [],
                "user_nickname": "",
            }

    return None


def _target_fetch_url(url_or_id: str) -> str | None:
    """Keep ``xsec_token`` on a link to RedNote itself. Any other host gives the canonical URL."""
    raw = (url_or_id or "").strip()
    note_id = extract_note_id(raw)
    if not note_id:
        return None
    try:
        link = urllib.parse.urlsplit(raw)
        host = link.hostname or ""
    except ValueError:
        return clean_note_url(note_id)
    if "xsec_token=" in link.query and host in _NOTE_HOSTS:
        return f"https://{host}{link.path}?{link.query}"  # rebuilt, so nothing else of the address is used
    return clean_note_url(note_id)


def fetch_note(
    url_or_id: str,
    *,
    timeout: int = DEFAULT_TIMEOUT_S,
    today: date | None = None,
    fetcher: Callable[[str], tuple[int, str, str]] | None = None,
) -> dict | None:
    """Fetch and parse a single RedNote note over pure HTTP."""
    target = _target_fetch_url(url_or_id)
    if not target:
        return None
    fetch = fetcher or (lambda u: _fetch_html(u, timeout=timeout))
    try:
        status, final_url, html = fetch(target)
    except Exception:
        return None
    if status != 200 or not html:
        return None
    return parse_note_html(html, requested_url=target, final_url=final_url, today=today)


def fetch_notes(
    urls_or_ids: list[str] | tuple[str, ...],
    *,
    max_workers: int = DEFAULT_WORKERS,
    timeout: int = DEFAULT_TIMEOUT_S,
    today: date | None = None,
    fetcher: Callable[[str], tuple[int, str, str]] | None = None,
) -> dict:
    """Fetch multiple RedNote note pages concurrently over pure HTTP.

    Returns ``{"notes": [...], "skipped": [...]}`` where ``skipped`` lists
    URLs that redirected to ``/login``/``/404`` or could not be fetched.
    """
    unique_targets: dict[str, str] = {}
    for item in urls_or_ids:
        note_id = extract_note_id(str(item or ""))
        target = _target_fetch_url(str(item or ""))
        if not note_id or not target:
            continue
        existing = unique_targets.get(note_id)
        if existing is None or ("xsec_token=" in target and "xsec_token=" not in existing):
            unique_targets[note_id] = target

    if not unique_targets:
        return {"notes": [], "skipped": []}

    notes: list[dict] = []
    skipped: list[str] = []
    workers = max(1, min(max_workers, len(unique_targets)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(fetch_note, target, timeout=timeout, today=today, fetcher=fetcher): target
            for target in unique_targets.values()
        }
        for fut in as_completed(futures):
            target = futures[fut]
            result = fut.result()
            if result is not None:
                notes.append(result)
            else:
                skipped.append(target)

    return {"notes": notes, "skipped": skipped}


def extract_rednote_ids_from_html(html: str) -> list[str]:
    """Extract unique 24-hex RedNote note IDs from a search results HTML page."""
    seen: set[str] = set()
    ordered: list[str] = []
    for m in _REDNOTE_LINK_RE.finditer(html or ""):
        nid = m.group(1).lower()
        if nid not in seen:
            seen.add(nid)
            ordered.append(nid)
    return ordered


def discover_note_urls(
    queries: list[str] | tuple[str, ...],
    *,
    timeout: int = DEFAULT_TIMEOUT_S,
    fetcher: Callable[[str], tuple[int, str, str]] | None = None,
) -> list[str]:
    """Discover public RedNote note URLs over pure HTTP via Yahoo Japan search.

    Uses Tabetai's shared per-host pacing (``paced.turn``), requires no login
    or cookies, and stops gracefully on non-200 responses.
    """
    fetch = fetcher or (lambda u: _fetch_html(u, timeout=timeout))
    seen: set[str] = set()
    urls: list[str] = []
    for query in queries:
        q = (query or "").strip()
        if not q:
            continue
        search_url = f"{_YAHOO_SEARCH_URL}?p={urllib.parse.quote(q)}"
        try:
            status, _final, html = fetch(search_url)
        except Exception:
            continue
        if status != 200 or not html:
            continue
        for nid in extract_rednote_ids_from_html(html):
            if nid not in seen:
                seen.add(nid)
                canonical = clean_note_url(nid)
                if canonical:
                    urls.append(canonical)
    return urls


def fetch_and_select_notes(
    urls_or_ids: list[str] | tuple[str, ...],
    *,
    name: str,
    area: str = "",
    aliases: tuple[str, ...] | list[str] = (),
    min_notes: int = MIN_NOTES,
    max_notes: int = DEFAULT_MAX_NOTES,
    recent_days: int = RECENT_DAYS,
    max_workers: int = DEFAULT_WORKERS,
    timeout: int = DEFAULT_TIMEOUT_S,
    today: date | None = None,
    simplify: Callable[[str], str] | None = None,
    fetcher: Callable[[str], tuple[int, str, str]] | None = None,
) -> dict:
    """Fetch candidate RedNote notes over pure HTTP, filter by branch, and rank."""
    fetched = fetch_notes(
        urls_or_ids,
        max_workers=max_workers,
        timeout=timeout,
        today=today,
        fetcher=fetcher,
    )
    selected = select_notes(
        fetched["notes"],
        name=name,
        area=area,
        aliases=aliases,
        min_notes=min_notes,
        max_notes=max_notes,
        recent_days=recent_days,
        today=today,
        simplify=simplify,
    )
    return {
        "fetched": len(fetched["notes"]),
        "skipped": fetched["skipped"],
        "selected": selected,
    }
