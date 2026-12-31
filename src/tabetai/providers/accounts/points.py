"""Points balance lookup (authenticated, read-only).

Tabelog V points are read here over plain HTTP or from a browser page.
The other platforms in ``point_programs.py`` are read only from a page
that the signed-in browser hands over; no request is sent for them.

Tabelog:

The balance/history page is https://tabelog.com/setting/tpoint/history/
(linked from the official guide https://tabelog.com/tpoint/guide).
Unauthenticated it 302-redirects to /account/login, so the lookup needs
the user's own logged-in session cookie. The cookie is read once from
the TABETAI_TABELOG_COOKIE environment variable or a local cookie file
(Netscape format or a raw "name=value; ..." header), sent only to
tabelog.com, and never cached, logged, or stored. Responses are never
cached either: a balance is personal and volatile.

When no session is available or the page redirects to login, the result
says login_required instead of inventing a balance.
"""
import html
import os
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request

from tabetai.providers.transport import web

POINTS_URL = "https://tabelog.com/setting/tpoint/history/"
GUIDE_URL = "https://tabelog.com/tpoint/guide"
MAX_BYTES = 4 * 1024 * 1024


def _parse_cookie_text(text):
    """Netscape cookie-file text or a raw Cookie header -> header value."""
    pairs = []
    for ln in text.splitlines():
        if ln.startswith("#HttpOnly_"):
            ln = ln[len("#HttpOnly_"):]
        elif not ln.strip() or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) >= 7 and "tabelog.com" in parts[0]:
            pairs.append(f"{parts[5]}={parts[6]}")
        elif "=" in ln and "\t" not in ln:
            pairs.append(ln.strip().rstrip(";"))
    return "; ".join(pairs)


def _cookie_header(cookie_file=None, environ=None, cookie_stdin=False,
                   stdin=None):
    """Resolve the session cookie for one invocation; never stored.

    Precedence: --cookie-stdin (host-mediated ephemeral handoff: the
    host pipes the tabelog.com cookies in, they exist only in this
    process's memory -- never argv, disk, or logs) > env var > file.
    """
    if cookie_stdin:
        text = (stdin if stdin is not None else sys.stdin).read()
        return _parse_cookie_text(text or "")
    environ = os.environ if environ is None else environ
    raw = environ.get("TABETAI_TABELOG_COOKIE", "").strip()
    if not raw and cookie_file:
        with open(cookie_file, encoding="utf-8") as f:
            raw = _parse_cookie_text(f.read())
    return raw


def _html_input(args, stdin=None):
    """Saved-page HTML from --html-file / --html-stdin, else None.

    --html-stdin is the data-sync path: the logged-in browser hands the
    authenticated page over in memory, so raw account HTML never has
    to be written to a temp file on disk.
    """
    if getattr(args, "html_stdin", False) or getattr(args, "text_stdin", False):
        # --text-stdin: browser returns innerText only (much smaller/faster
        # than HTML, no screenshots); parsers work on plain text as-is.
        return (stdin if stdin is not None else sys.stdin).read()
    if getattr(args, "html_file", None):
        with open(args.html_file, encoding="utf-8") as f:
            return f.read()
    return None


def fetch_points_html(cookie):
    """GET the points page with the session cookie; None = login needed."""
    req = Request(POINTS_URL, headers={
        "User-Agent": "Mozilla/5.0 (tabetai points lookup)",
        "Accept-Language": "ja",
        "Cookie": cookie,
    })
    try:
        with web.urlopen(req, 25, "tabelog", follow=False) as res:
            if res.status != 200:
                return None
            return res.read(MAX_BYTES).decode("utf-8", "ignore")
    except HTTPError as exc:
        exc.close()
        # 302 to /account/login (no redirect following) = session expired.
        if exc.code in (301, 302, 303, 307, 308, 401, 403):
            return None
        raise


def _text(page):
    page = re.sub(r"(?is)<(script|style).*?</\1>", " ", page)
    page = re.sub(r"(?s)<[^>]+>", "\n", page)
    lines = [html.unescape(ln).strip() for ln in page.splitlines()]
    return [ln for ln in lines if ln]


def _num(s):
    return int(s.replace(",", ""))


def parse_points(page):
    """Parse balance / limited points / expiry / history from the page.

    Unknown fields stay None -- never invented.
    """
    lines = _text(page)
    joined = "\n".join(lines)
    out = {"balance": None, "limited_balance": None, "expiry": None,
           "limited_expiry": None, "history": []}

    m = re.search(r"保有Vポイント\D{0,20}?([\d,]+)\s*(?:pt|ポイント)", joined)
    if m:
        out["balance"] = _num(m.group(1))
    m = re.search(r"食べログ限定Vポイント\D{0,20}?([\d,]+)\s*(?:pt|ポイント)", joined)
    if m:
        out["limited_balance"] = _num(m.group(1))
    if out["balance"] is None:  # generic fallback: largest "N pt" near 有効期限
        m = re.search(r"([\d,]+)\s*pt", joined)
        if m:
            out["balance"] = _num(m.group(1))

    for m in re.finditer(r"(食べログ限定Vポイント)?\s*有効期限\D{0,10}?"
                         r"(\d{4})[/年.-](\d{1,2})[/月.-](\d{1,2})", joined):
        date = f"{m.group(2)}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"
        if m.group(1):
            out["limited_expiry"] = out["limited_expiry"] or date
        else:
            out["expiry"] = out["expiry"] or date

    # History rows: date + signed points on nearby lines.
    for i, ln in enumerate(lines):
        dm = re.fullmatch(r"(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})", ln)
        if not dm:
            continue
        window = lines[i:i + 4]
        pm = next((re.search(r"([+-]?[\d,]+)\s*(?:pt|ポイント)", w)
                   for w in window[1:] if re.search(r"[+-]?[\d,]+\s*(?:pt|ポイント)", w)), None)
        if pm:
            out["history"].append({
                "date": f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}",
                "points": _num(pm.group(1)),
                "label": next((w for w in window[1:]
                               if not re.search(r"[+-]?[\d,]+\s*(?:pt|ポイント)", w)), ""),
            })
    out["history"] = out["history"][:20]
    return out


EXPIRY_SOON_DAYS = 30
EXPIRY_URGENT_DAYS = 7


def _expiry_alert(kind, balance, expiry, today):
    """One expiry bucket -> proactive-reminder decision (never invented)."""
    if not expiry:
        return {"kind": kind, "balance": balance, "expiry": None,
                "days_until_expiry": None, "level": "unknown",
                "remind": False}
    from datetime import date as _date
    days = (_date.fromisoformat(expiry) - today).days
    if not balance:
        level, remind = "none", False
    elif days < 0:
        level, remind = "expired", True
    elif days <= EXPIRY_URGENT_DAYS:
        level, remind = "urgent", True
    elif days <= EXPIRY_SOON_DAYS:
        level, remind = "soon", True
    else:
        level, remind = "ok", False
    return {"kind": kind, "balance": balance, "expiry": expiry,
            "days_until_expiry": days, "level": level, "remind": remind,
            "remind_from": None}


def expiry_alerts(result, today=None):
    """V-point expiry alerts: remind within 30 days, urgent within 7.

    Wayne approved proactive expiry reminders (2026-12-22). The CLI
    cannot poll Tabelog on its own -- it holds no session -- so the
    agent schedules the reminder from a known expiry (this lookup, or
    the limited-points expiry computed at booking success: the 28th
    six months after the visit) and tells the user immediately when
    `remind` is true. `remind_from` is 30 days before expiry.
    """
    from datetime import date as _date, timedelta
    if today is None:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
    alerts = [
        _expiry_alert("balance", result.get("balance"),
                      result.get("expiry"), today),
        _expiry_alert("limited_balance", result.get("limited_balance"),
                      result.get("limited_expiry"), today),
    ]
    for a in alerts:
        if a["expiry"]:
            a["remind_from"] = (_date.fromisoformat(a["expiry"])
                                - timedelta(days=EXPIRY_SOON_DAYS)).isoformat()
    return {"today_jst": today.isoformat(), "soon_days": EXPIRY_SOON_DAYS,
            "urgent_days": EXPIRY_URGENT_DAYS,
            "remind": any(a["remind"] for a in alerts), "alerts": alerts}


def _program_alerts(result, today):
    """The same reminder rule as Tabelog, one alert for each expiry date shown."""
    from datetime import date as _date, datetime, timedelta
    from zoneinfo import ZoneInfo
    today = today or datetime.now(ZoneInfo("Asia/Tokyo")).date()
    alerts = []
    for item in result["expiring"]:
        # An unknown amount still needs its reminder, so only a known zero is silent.
        known = item["points"] is not None
        alert = _expiry_alert("expiring", item["points"] if known else 1, item["expiry"], today)
        alert["balance"] = item["points"]
        alert["remind_from"] = (_date.fromisoformat(item["expiry"])
                                - timedelta(days=EXPIRY_SOON_DAYS)).isoformat()
        alerts.append(alert)
    return {"today_jst": today.isoformat(), "soon_days": EXPIRY_SOON_DAYS,
            "urgent_days": EXPIRY_URGENT_DAYS,
            "remind": any(a["remind"] for a in alerts), "alerts": alerts}


LOGIN_LINKS = ("login", "log in", "sign in", "ログイン")


def _program_points(provider, args, today, stdin):
    """Balance of a platform other than Tabelog, from a page the browser returned."""
    from tabetai.providers.accounts.envelope import (EnvelopeError, envelope_input, page_looks_logged_out,
                                                     parse_envelope, public_meta)
    from tabetai.providers.accounts.point_programs import PROGRAMS, parse_program
    program = PROGRAMS[provider]
    base = {"provider": provider, "program": program.name, "balance": None, "login_required": False,
            "points_url": program.start_url, "guide_url": program.guide_url}
    raw, logged_out = envelope_input(args, stdin), False
    if raw is not None:
        try:
            env = parse_envelope(raw, "points", program.hosts)
        except EnvelopeError as exc:
            return {**base, "envelope_error": exc.code,
                    "reason": "browser envelope failed validation; nothing was parsed or stored"}
        base["sync"] = public_meta(env["meta"])
        logged_out = any(page_looks_logged_out(page) for page in env["pages"])
        lines = [line for page in env["pages"]
                 for line in [" ".join(cells) for cells in page["rows"]] + page["visible_text"].splitlines() if line.strip()]
    else:
        page = _html_input(args, stdin)
        if page is None:
            return {**base, "browser_sync_required": True,
                    "reason": "this platform is read from the user's signed-in browser page only",
                    "next_command": f"tabetai session-sync --provider {provider} --purpose points"}
        lines = _text(page)
    result = {**base, **parse_program(program, lines), "note": program.note}
    if result["balance"] is None and result["limited_balance"] is None and not result["linked_balances"]:
        # A signed-out visit can also end on the public front page, where only a login link shows it.
        if logged_out or any(line.strip().lower() in LOGIN_LINKS for line in lines):
            return {**base, "login_required": True, "reason": "the page is signed out; session missing or expired"}
        result["parse_warning"] = "balance not found on the page; do not invent a balance"
    result["expiry_alerts"] = _program_alerts(result, today)
    return result


def points(args, today=None, stdin=None):
    """CLI entry: `points [--cookie-file F | --cookie-stdin |
    --html-file F | --html-stdin | --text-stdin | --envelope-stdin]`.

    `--provider` names another platform, read from a browser page only."""
    provider = getattr(args, "provider", None) or "tabelog"
    if provider != "tabelog":
        return _program_points(provider, args, today, stdin)
    from tabetai.providers.accounts.envelope import (EnvelopeError,
                                            envelope_input,
                                            parse_envelope, public_meta)
    sync_meta = None
    raw_envelope = envelope_input(args, stdin)
    if raw_envelope is not None:
        try:
            env = parse_envelope(raw_envelope, "points")
        except EnvelopeError as exc:
            return {"envelope_error": exc.code, "balance": None,
                    "login_required": False,
                    "reason": "browser envelope failed validation; "
                              "nothing was parsed or stored",
                    "points_url": POINTS_URL, "guide_url": GUIDE_URL}
        sync_meta = public_meta(env["meta"])
        if env["meta"]["login_required"]:
            return {"login_required": True, "balance": None,
                    "sync": sync_meta,
                    "reason": "envelope shows a Tabelog login page; "
                              "session missing or expired",
                    "points_url": POINTS_URL, "guide_url": GUIDE_URL}
        # Rows first (structured cells), visible text as fallback,
        # joined so the existing parser sees one page.
        chunks = []
        for env_page in env["pages"]:
            chunks.extend(" ".join(cells) for cells in env_page["rows"])
            chunks.append(env_page["visible_text"])
        page = "\n".join(chunks)
    else:
        page = _html_input(args, stdin)
    if page is None:
        cookie = _cookie_header(getattr(args, "cookie_file", None),
                                cookie_stdin=getattr(args, "cookie_stdin",
                                                     False),
                                stdin=stdin)
        if not cookie:
            return {"login_required": True, "balance": None,
                    "reason": "no Tabelog session cookie available",
                    "points_url": POINTS_URL, "guide_url": GUIDE_URL}
        page = fetch_points_html(cookie)
    if page is None or "/account/login" in page[:2000] and "保有Vポイント" not in page:
        return {"login_required": True, "balance": None,
                "reason": "Tabelog session missing or expired",
                "points_url": POINTS_URL, "guide_url": GUIDE_URL}
    result = parse_points(page)
    result.update({"login_required": False, "points_url": POINTS_URL,
                   "guide_url": GUIDE_URL,
                   "note": "1 pt = ¥1 on Tabelog bookings; limited points "
                           "expire on the 28th six months after the visit"})
    result["expiry_alerts"] = expiry_alerts(result, today)
    if sync_meta is not None:
        result["sync"] = sync_meta
    if result["balance"] is None:
        result["parse_warning"] = ("balance not found on the page; layout may "
                                   "have changed -- do not invent a balance")
    return result
