"""Tabelog visit-history taste profile over plain HTTP (consent-first).

Pure HTTP, no browser. Same session handling as points.py: the user's own
cookie is read once (TABETAI_TABELOG_COOKIE / --cookie-file), sent only to
tabelog.com, never cached, logged, or stored.

The history page URL is not guessed: we fetch the known authenticated
points page and follow its own navigation link whose text mentions
予約履歴 / 予約確認 / 来店履歴. If no such link exists we say so
(history_link_not_found) instead of inventing an endpoint -- the live
logged-in layout still needs one real-account verification.

Consent gate: without --consent nothing is fetched. Raw visits are
analyzed in memory only; the output and the optional saved profile carry
aggregates (genre/area/price-band distributions, recency, repeat ratio),
never restaurant names, dates, booking numbers, or amounts.
"""
import html
import json
import os
import re
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tabetai.providers.accounts.envelope import (EnvelopeError, envelope_input,
                                        parse_envelope, public_meta)
from tabetai.providers.accounts.points import (POINTS_URL, _cookie_header,
                                      _html_input, _text)

MAX_BYTES = 4 * 1024 * 1024
MAX_PAGES = 5
PACING_S = 0.5
DEFAULT_PROFILE = "~/workspace/tabetai-taste-profile.json"
HISTORY_LINK_WORDS = ("予約履歴", "予約確認", "来店履歴", "予約・来店", "予約一覧")

# Genre keyword map (Japanese page text -> stable genre key).
GENRES = {
    "sushi": ("寿司", "鮨", "すし"), "ramen": ("ラーメン", "らーめん"),
    "yakiniku": ("焼肉",), "yakitori": ("焼鳥", "焼き鳥"),
    "izakaya": ("居酒屋",), "washoku": ("和食", "割烹", "懐石", "会席"),
    "soba": ("そば", "蕎麦"), "udon": ("うどん",),
    "nabe": ("鍋", "しゃぶ", "すき焼き"), "oden": ("おでん",),
    "seafood": ("海鮮", "魚介"), "steak": ("ステーキ", "鉄板焼"),
    "italian": ("イタリアン", "パスタ"), "french": ("フレンチ",),
    "chinese": ("中華",), "korean": ("韓国", "焼肉韓国"),
    "cafe": ("カフェ", "喫茶"), "dessert": ("スイーツ", "ケーキ"),
    "tonkatsu": ("とんかつ",), "tempura": ("天ぷら", "天麩羅"),
    "unagi": ("うなぎ", "鰻"), "curry": ("カレー",),
    "burger": ("バーガー",), "bar": ("バー", "bar"),
}
AREAS = ("銀座", "新宿", "渋谷", "池袋", "六本木", "品川", "東京駅", "上野",
         "浅草", "秋葉原", "恵比寿", "中目黒", "吉祥寺", "横浜", "大阪",
         "梅田", "難波", "心斎橋", "京都", "神戸", "名古屋", "福岡",
         "博多", "札幌", "仙台", "広島", "那覇")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _fetch(url, cookie, opener=None):
    """GET one tabelog.com page; None = login needed. 429 raises."""
    if urlparse(url).hostname not in ("tabelog.com", "yoyaku.tabelog.com"):
        raise ValueError(f"refusing non-Tabelog host: {url}")
    opener = opener or build_opener(_NoRedirect())
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (tabetai history lookup)",
        "Accept-Language": "ja", "Cookie": cookie})
    try:
        with opener.open(req, timeout=25) as res:
            if res.status != 200:
                return None
            return res.read(MAX_BYTES).decode("utf-8", "ignore")
    except HTTPError as exc:
        exc.close()
        if exc.code in (301, 302, 303, 307, 308, 401, 403):
            return None
        raise  # 429 = hard stop, caller reports it


def find_history_url(page, base=POINTS_URL):
    """Discover the reservation-history link from an authenticated page."""
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                         page, re.S | re.I):
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if any(w in text for w in HISTORY_LINK_WORDS):
            url = urljoin(base, html.unescape(m.group(1)))
            if urlparse(url).hostname in ("tabelog.com", "yoyaku.tabelog.com"):
                return url
    return None


def _next_url(page, base):
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                         page, re.S | re.I):
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if text in ("次へ", "次のページ", "»", "›") or "rel=\"next\"" in m.group(0):
            url = urljoin(base, html.unescape(m.group(1)))
            if urlparse(url).hostname in ("tabelog.com", "yoyaku.tabelog.com"):
                return url
    return None


def parse_visits(page, assume_visited=False):
    """Generic visit rows: date + nearby genre/area/price signals.

    Restaurant names are used only in-memory for the repeat ratio and are
    never returned. Unknown fields stay absent, never invented.
    """
    from tabetai.providers.accounts import visits as structured

    if structured.has_venue_links(page):
        # Keep status and price within the restaurant row even across booking-number lines.
        return [{"date": row["date"], "status": row.get("status") or "unknown",
                 "genres": row.get("cuisines", []), "areas": [row["prefecture"]] if row.get("prefecture") else [],
                 "price": row.get("price_jpy"), "_name_hint": row["venue"]}
                for row in structured.parse_page(page, assume_visited) if row.get("date")]
    lines = _text(page)
    visits = []
    for i, ln in enumerate(lines):
        dm = re.search(r"(20\d{2})[/年.-](\d{1,2})[/月.-](\d{1,2})", ln)
        if not dm:
            continue
        window = " ".join(lines[max(0, i - 3):i + 5])
        status_window = " ".join(lines[i:i + 2])  # status sits on/just after the date line; wider windows bleed into the next row
        if any(w in status_window for w in ("キャンセル", "取消")):
            status = "cancelled"
        elif any(w in status_window for w in ("来店済", "来店完了")) or assume_visited:
            # assume_visited: source is the visited-restaurants list itself,
            # where rows are visited by definition (cancelled still excluded
            # above, future dates excluded in taste_profile).
            status = "visited"
        else:
            status = "unknown"
        genres = [g for g, words in GENRES.items()
                  if any(w in window for w in words)]
        areas = [a for a in AREAS if a in window]
        pm = re.search(r"[¥￥]\s*([\d,]+)", window)
        visits.append({
            "date": f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}",
            "status": status, "genres": genres, "areas": areas,
            "price": int(pm.group(1).replace(",", "")) if pm else None,
            "_name_hint": lines[i - 1] if i else "",
        })
    return visits


def parse_visit_rows(rows, assume_visited=False):
    """Envelope rows -> visits. One row = one visit; no window bleed
    into neighbouring rows (the innerText parser's known weakness)."""
    visits = []
    for cells in rows:
        joined = " ".join(cells)
        dm = re.search(r"(20\d{2})[/年.-](\d{1,2})[/月.-](\d{1,2})", joined)
        if not dm:
            continue
        if any(w in joined for w in ("キャンセル", "取消")):
            status = "cancelled"
        elif any(w in joined for w in ("来店済", "来店完了")) \
                or assume_visited:
            status = "visited"
        else:
            status = "unknown"
        pm = re.search(r"[¥￥]\s*([\d,]+)", joined)
        visits.append({
            "date": f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}",
            "status": status,
            "genres": [g for g, words in GENRES.items()
                       if any(w in joined for w in words)],
            "areas": [a for a in AREAS if a in joined],
            "price": int(pm.group(1).replace(",", "")) if pm else None,
            "_name_hint": cells[0] if cells else "",
        })
    return visits


def _dedupe_visits(visits):
    seen, out = set(), []
    for v in visits:
        key = (v["date"], v["status"], v.get("_name_hint", ""),
               v.get("price"))
        if key in seen:
            continue
        seen.add(key)
        out.append(v)
    return out


def taste_profile(visits, today=None):
    """Aggregate-only profile; no names/dates/amounts leave this function."""
    today = today or date.today()
    # Only actually-visited rows count: cancelled, future reservations,
    # and unknown-status rows are all excluded.
    usable = [v for v in visits if v["status"] == "visited"
              and v["date"] <= today.isoformat()]
    genres, areas, bands = Counter(), Counter(), Counter()
    repeat_names = Counter(v["_name_hint"] for v in usable if v["_name_hint"])
    for v in usable:
        try:
            age_days = max(0, (today - date.fromisoformat(v["date"])).days)
        except ValueError:
            age_days = 365
        weight = 0.5 ** (age_days / 365)  # one-year half-life
        for g in v["genres"]:
            genres[g] += weight
        for a in v["areas"]:
            areas[a] += weight
        if v["price"]:
            band = ("<=3000" if v["price"] <= 3000 else
                    "3001-8000" if v["price"] <= 8000 else
                    "8001-15000" if v["price"] <= 15000 else ">15000")
            bands[band] += weight

    def dist(counter):
        total = sum(counter.values())
        if not total:
            return {}
        return {k: round(v / total, 3)
                for k, v in counter.most_common(10)}

    n = len(usable)
    return {
        "visits_analyzed": n,
        "excluded_not_visited": len(visits) - n,
        "genre_distribution": dist(genres),
        "area_distribution": dist(areas),
        "price_band_distribution": dist(bands),
        "repeat_ratio": round(
            sum(c - 1 for c in repeat_names.values() if c > 1) / n, 3)
        if n else None,
        "derived_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "note": "aggregate only; raw history not stored; bounded bonus, "
                "never a hard filter",
    }


def history(args, today=None, fetcher=None, stdin=None, *, summarize_visits=None):
    """CLI entry: `history --consent [--cookie-file F | --cookie-stdin |
    --html-file F | --html-stdin] [--save-profile [PATH]] [--revoke]`."""
    profile_path = Path(os.path.expanduser(
        getattr(args, "profile_file", None) or DEFAULT_PROFILE))
    if getattr(args, "revoke", False):
        existed = profile_path.exists()
        if existed:
            profile_path.unlink()
        return {"revoked": True, "profile_deleted": existed,
                "note": "history use stopped; derived profile deleted"}
    if not getattr(args, "consent", False):
        return {"consent_required": True, "fetched": False,
                "reason": "visit-history analysis needs explicit user "
                          "consent first; nothing was fetched"}
    fetch = fetcher or _fetch
    visits, pages = [], 0
    sync_meta = None
    raw_envelope = envelope_input(args, stdin)
    if raw_envelope is not None:
        purpose = "visited-list" if getattr(args, "visited_list", False) \
            else "history"
        try:
            env = parse_envelope(raw_envelope, purpose)
        except EnvelopeError as exc:
            return {"envelope_error": exc.code, "fetched": False,
                    "reason": "browser envelope failed validation; "
                              "nothing was parsed or stored"}
        sync_meta = public_meta(env["meta"])
        if env["meta"]["login_required"]:
            return {"login_required": True, "fetched": False,
                    "sync": sync_meta,
                    "reason": "envelope shows a Tabelog login page; "
                              "session missing or expired"}
        for page in env["pages"]:
            assume = bool(getattr(args, "visited_list", False)) \
                or "visited_restaurants" in page["final_url"] \
                or page["purpose"] == "visited-list"
            row_visits = parse_visit_rows(page["rows"], assume)
            # Rows first (structured, no bleed); text only as fallback.
            visits.extend(row_visits or parse_visits(
                page["visible_text"], assume_visited=assume))
        visits = _dedupe_visits(visits)
        pages = len(env["pages"])
        page_html = None
    else:
        page_html = _html_input(args, stdin)
    if raw_envelope is not None:
        pass  # visits/pages already from the envelope
    elif page_html is not None:
        visits = parse_visits(page_html, assume_visited=getattr(args, 'visited_list', False))
        pages = 1
    else:
        cookie = _cookie_header(getattr(args, "cookie_file", None),
                                cookie_stdin=getattr(args, "cookie_stdin",
                                                     False),
                                stdin=stdin)
        if not cookie:
            return {"login_required": True, "fetched": False,
                    "reason": "no Tabelog session cookie available; "
                              "guest bookings have no account history"}
        page = fetch(POINTS_URL, cookie)
        if page is None:
            return {"login_required": True, "fetched": False,
                    "reason": "Tabelog session missing or expired"}
        url = find_history_url(page)
        if not url:
            return {"history_link_not_found": True, "fetched": False,
                    "reason": "no 予約履歴 link on the authenticated page; "
                              "layout unverified, endpoint not guessed"}
        while url and pages < MAX_PAGES:
            if pages:
                time.sleep(PACING_S)
            page = fetch(url, cookie)  # 429 propagates = hard stop
            if page is None:
                return {"login_required": True, "fetched": pages > 0,
                        "reason": "session expired during history fetch"}
            visits.extend(parse_visits(page))
            pages += 1
            url = _next_url(page, url)
    profile = taste_profile(visits, today)
    result = {"consent": True, "pages_fetched": pages,
              "taste_profile": profile, "raw_history_stored": False}
    if sync_meta is not None:
        result["sync"] = sync_meta
        if sync_meta.get("has_next_page") and pages < MAX_PAGES:
            result["more_pages_available"] = True
    if not visits:
        result["parse_warning"] = ("no visit rows parsed; layout may have "
                                   "changed -- do not invent history")
    if summarize_visits is not None:
        result.update(summarize_visits(visits))
        return result
    if getattr(args, "save_profile", False):
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        profile_path.write_text(json.dumps(
            {"consent": True, "taste_profile": profile},
            ensure_ascii=False, indent=2), encoding="utf-8")
        result["profile_saved"] = str(profile_path)
    return result
