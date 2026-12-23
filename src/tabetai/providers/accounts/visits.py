"""Past Tabelog visits from the user's own session (read-only, never cached).

The history page address is never guessed: the host supplies one it saw, or it
is taken from a link on the logged-in points page. A logged-in browser may
also hand over page text on stdin, so the cookie never leaves the browser.
Only rows marked as visited count. Unknown fields stay None. Nothing here
writes to disk or logs.
"""

import html
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tabetai.domain.taste import cuisines_in
from tabetai.providers.accounts.points import POINTS_URL, _cookie_header, _text as _lines

HOSTS = {"tabelog.com", "yoyaku.tabelog.com"}
HISTORY_LINKS = ("予約履歴", "予約確認", "来店履歴", "予約・来店", "予約一覧")
MAX_BYTES = 4 * 1024 * 1024
MAX_PAGES = 10
PAGE_INTERVAL = 1.5
VENUE = re.compile(r"/([a-z]+)/A\d{4}/A\d{6}/(\d{6,9})/?(?:[?#]|$)")
LINK = re.compile(r"<a\b[^>]*?href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.S | re.I)
UNSAFE = re.compile(r"cancel|delete|logout|login|edit|submit|update|destroy|payment|card", re.I)
CANCELLED = ("キャンセル済", "キャンセルしました", "取消済", "予約取消", "已取消", "cancelled", "canceled")
VISITED = ("来店済", "来店完了", "已到店", "已來店", "已来店")
NO_SHOW = ("無断キャンセル", "no-show", "no show")

# A bare word is enough inside one row, but not in page-wide text.
ROW_CANCELLED = (*CANCELLED, "キャンセル", "取消")
AREAS = {
    "tokyo": (
        "東京",
        "銀座",
        "新宿",
        "渋谷",
        "池袋",
        "六本木",
        "品川",
        "上野",
        "浅草",
        "秋葉原",
        "恵比寿",
        "中目黒",
        "吉祥寺",
    ),
    "kanagawa": ("横浜", "鎌倉"),
    "osaka": ("大阪", "梅田", "難波", "心斎橋"),
    "kyoto": ("京都",),
    "hyogo": ("神戸",),
    "aichi": ("名古屋",),
    "fukuoka": ("福岡", "博多"),
    "hokkaido": ("札幌", "函館"),
    "miyagi": ("仙台",),
    "hiroshima": ("広島",),
    "okinawa": ("那覇", "沖縄"),
}


class HistoryUnavailable(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def validate_url(url):
    parts = urlsplit(url or "")
    if (
        parts.scheme != "https"
        or parts.hostname not in HOSTS
        or parts.port not in (None, 443)
        or parts.username
        or parts.password
    ):
        raise ValueError("history page must be an https://tabelog.com address")
    if UNSAFE.search(parts.path) or UNSAFE.search(parts.query):
        raise ValueError("history page address looks like an action, not a read-only list")
    return url


def fetch_page(url, cookie, opener=None):
    opener = opener or build_opener(_NoRedirect())
    request = Request(
        validate_url(url),
        headers={
            "User-Agent": "Mozilla/5.0 (tabetai history lookup)",
            "Accept-Language": "ja",
            "Cookie": cookie,
        },
    )
    try:
        with opener.open(request, timeout=25) as response:
            if response.status != 200:
                raise HistoryUnavailable("unexpected_response")
            raw = response.read(MAX_BYTES + 1)
    except HTTPError as error:
        error.close()
        if error.code in (301, 302, 303, 307, 308, 401):
            raise HistoryUnavailable("login_required") from None
        if error.code in (403, 429):
            raise HistoryUnavailable("provider_denied") from None
        raise HistoryUnavailable("provider_unavailable") from None
    except OSError:
        raise HistoryUnavailable("provider_unavailable") from None
    if len(raw) > MAX_BYTES:
        raise HistoryUnavailable("response_too_large")
    return raw.decode("utf-8", "ignore")


def _text(markup):
    markup = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", markup))).strip()


def _fields(text):
    """Typed signals in one row's text; unknown values stay None."""
    clock = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)", text)
    people = re.search(r"(\d{1,2})\s*(?:名|人|位)", text)
    price = re.search(r"[¥￥]\s*([\d,]{3,9})|([\d,]{3,9})\s*円", text)
    low = text.lower()
    return {
        "time": f"{int(clock[1]):02d}:{clock[2]}" if clock else None,
        "people": int(people[1]) if people else None,
        "price_jpy": int((price[1] or price[2]).replace(",", "")) if price else None,
        "status": "no_show"
        if any(w in low for w in NO_SHOW)
        else "cancelled"
        if any(w in low for w in ROW_CANCELLED)
        else "visited"
        if any(w in low for w in VISITED)
        else None,
        "cuisines": cuisines_in(text),
    }


def has_venue_links(page):
    """The restaurant pattern matches the end of an href, not the entire HTML document."""
    return any(VENUE.search(html.unescape(link.group(1))) for link in LINK.finditer(page))


def parse_page(page, visited_list=False):
    """Rows from page HTML or browser innerText.

    ``visited_list`` means the page itself lists visited restaurants, so a row
    without a status counts as visited. Cancelled rows never do.
    """
    rows = parse_history(page) if has_venue_links(page) else _parse_lines(_lines(page))
    if visited_list:
        rows = [{**r, "status": r["status"] or "visited"} for r in rows]
    return rows


def _parse_lines(lines):
    """Rows of plain text, split so that neighbours do not lend each other values."""
    marks = [i for i, line in enumerate(lines) if _dates(line)]
    if not marks:
        return []
    closing = re.compile(
        "|".join([r"[¥￥]\s*\d", r"\d\s*円", *map(re.escape, (*ROW_CANCELLED, *NO_SHOW, *VISITED))]), re.I
    )
    # Either the date opens a row or the restaurant does; the last row tells which.
    date_first = bool(cuisines_in(*lines[marks[-1] : marks[-1] + 4])) and not (
        len(marks) == 1 and cuisines_in(*lines[max(0, marks[0] - 3) : marks[0]])
    )
    starts = []
    for n, mark in enumerate(marks):
        if date_first:
            starts.append(mark)
            continue
        floor = marks[n - 1] + 1 if n else max(0, mark - 3)
        ends = [i for i in range(floor, mark) if closing.search(lines[i])]
        starts.append(ends[-1] + 1 if ends else floor)
    rows = []
    for n, (start, mark) in enumerate(zip(starts, marks)):
        block = lines[start : starts[n + 1] if n + 1 < len(starts) else mark + 5]
        text = " ".join(block)
        name = next((x for x in block if not _dates(x)), "")
        rows.append(
            {
                "venue": name or f"row:{n}",
                "date": _dates(lines[mark])[0],
                "prefecture": next((p for p, words in AREAS.items() if any(w in text for w in words)), None),
                **_fields(text),
            }
        )
    return rows


def parse_history(page):
    """One row per booked/visited venue block. Layout-independent by design."""
    links = [(m, VENUE.search(html.unescape(m.group(1)))) for m in LINK.finditer(page)]
    # Repeated links to one venue (photo + name) belong to the same row.
    starts = []
    for match, venue in links:
        if venue and (
            not starts
            or starts[-1][1].group(2) != venue.group(2)
            or _dates(page[starts[-1][0].end() : match.start()])
        ):
            starts.append((match, venue))
    containers = [m.start() for m in re.finditer(r"<(?:li|tr|article|section)\b", page, re.I)]
    rows = []
    for index, (match, venue) in enumerate(starts):
        floor = starts[index - 1][0].end() if index else 0
        begin = max((c for c in containers if floor <= c <= match.start()), default=match.start())
        if index + 1 < len(starts):
            limit = starts[index + 1][0].start()
            end = max((c for c in containers if match.end() < c <= limit), default=limit)
        else:
            closing = re.search(r"</(?:ul|ol|table|main|article|section)>", page[match.end() :], re.I)
            end = match.end() + closing.start() if closing else len(page)
        text = _text(page[begin:end])
        dates = _dates(text)
        rows.append(
            {
                "venue": venue.group(2),
                "prefecture": venue.group(1),
                "date": dates[0] if dates else None,
                **_fields(text),
            }
        )
    return rows


def _dates(text):
    found = []
    for year, month, day in re.findall(r"(20\d{2})\s*[/年.-]\s*(\d{1,2})\s*[/月.-]\s*(\d{1,2})", text):
        try:
            from datetime import date

            found.append(date(int(year), int(month), int(day)).isoformat())
        except ValueError:
            continue
    return found


def next_page(page, current):
    """Follow only a same-path rel=next link."""
    for match in re.finditer(r"<(?:a|link)\b[^>]*>", page, re.I):
        tag = match.group(0)
        href = re.search(r"href=[\"']([^\"']+)[\"']", tag)
        if href and re.search(r"rel=[\"'][^\"']*\bnext\b", tag, re.I):
            url = urljoin(current, html.unescape(href[1]))
            if urlsplit(url).path == urlsplit(current).path and url != current:
                try:
                    return validate_url(url)
                except ValueError:
                    return None
    return None


def find_history_url(page, base=POINTS_URL):
    """The page's own link to the booking history, or None. Never a guess."""
    for match in LINK.finditer(page):
        if any(word in _text(match.group(2)) for word in HISTORY_LINKS):
            try:
                return validate_url(urljoin(base, html.unescape(match.group(1))))
            except ValueError:
                continue
    return None


def read_stdin(stdin=None):
    """A page handed over by the logged-in browser; held in memory only."""
    text = (stdin or sys.stdin).read(MAX_BYTES + 1)
    if len(text) > MAX_BYTES:
        raise HistoryUnavailable("response_too_large")
    return text


def looks_logged_out(page):
    return "/account/login" in page[:4000] and not VENUE.search(page)


def fetch_history(
    *,
    url=None,
    cookie_file=None,
    cookie_stdin=False,
    stdin=None,
    max_pages=5,
    allowed=lambda: True,
    visited_list=False,
    fetch=fetch_page,
    sleep=time.sleep,
):
    """Return (visits, info). ``allowed`` is re-checked before every request."""
    if url:
        validate_url(url)
    cookie = _cookie_header(cookie_file, cookie_stdin=cookie_stdin, stdin=stdin)
    if not cookie:
        raise HistoryUnavailable("login_required")
    if not url:
        if not allowed():
            raise HistoryUnavailable("consent_revoked")
        page = fetch(POINTS_URL, cookie)
        if looks_logged_out(page):
            raise HistoryUnavailable("login_required")
        url = find_history_url(page)
        if not url:
            raise HistoryUnavailable("history_link_not_found")
        sleep(PAGE_INTERVAL)
    visits, pages, seen, stopped = [], 0, set(), None
    while url and pages < min(max(1, max_pages), MAX_PAGES):
        if not allowed():
            raise HistoryUnavailable("consent_revoked")
        if pages:
            sleep(PAGE_INTERVAL)
        seen.add(url)
        try:
            page = fetch(url, cookie)
        except HistoryUnavailable as error:
            if not pages:
                raise
            stopped = error.code
            break
        if looks_logged_out(page):
            raise HistoryUnavailable("login_required")
        pages += 1
        visits += parse_page(page, visited_list)
        url = next_page(page, url)
        if url in seen:
            break
    return visits, {"pages": pages, "stopped": stopped, "more_pages": bool(url and url not in seen)}
