"""Points programmes read from a signed-in browser page, one record per platform.

Tabelog keeps its own parser in ``points.py``. Every address, link name and
label below comes from the platform's own help page (``guide_url``) or public
points page. A balance counts only directly after one of its labels: a number
elsewhere on the page can be a pending amount, a history row or a reward's price.
"""
import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Program:
    name: str
    start_url: str
    guide_url: str
    hosts: tuple[str, ...]  # a leading dot also accepts every subdomain
    labels: tuple[str, ...]  # patterns, the most specific first
    note: str
    login_url: str = ""  # when start_url does not lead to the login page by itself
    follow_links: tuple[dict, ...] = ()
    limited_labels: tuple[str, ...] = ()
    linked_labels: tuple[tuple[str, str], ...] = ()  # (currency, pattern) of points kept elsewhere


PROGRAMS = {
    "tablecheck": Program(
        name="TC Points",
        start_url="https://www.tablecheck.com/en/account/tc-points",
        login_url="https://www.tablecheck.com/en/users/sign_in",
        guide_url="https://support-diners.tablecheck.com/hc/en-us/articles/55268964642585",
        hosts=("www.tablecheck.com", "tablecheck.com"),
        labels=("TC Points", "TCポイント"),
        follow_links=(
            {"text_any": ["View details", "詳細を表示"],
             "why": "opens the amounts by expiry date on the same page; expand it before returning the page"},
        ),
        note="Pending points are not in the balance. They arrive about 10 days after the visit. "
             "Points expire at the end of the sixth month, counting the month they were earned.",
    ),
    "ikyu": Program(
        name="一休ポイント",
        start_url="https://my.ikyu.com/member/point/history/",
        login_url="https://my.ikyu.com/login/",
        guide_url="https://faq.ikyu.com/app/answers/detail/a_id/188",
        hosts=(".ikyu.com",),
        labels=("保有一休ポイント", "保有ポイント数?", "一休ポイント"),
        limited_labels=("期間限定ポイント", "うち期間限定"),
        note="An account signed in with Yahoo! JAPAN ID shows no Ikyu balance on these pages. "
             "PayPay points are kept by PayPay and are not read.",
    ),
    "hotpepper": Program(
        name="リクルートポイント",
        start_url="https://point.recruit.co.jp/point/balanceRef/",
        guide_url="https://point.recruit.co.jp/sp/doc/info/point_details.html",
        hosts=("point.recruit.co.jp",),
        labels=("保有ポイント数?", "利用可能ポイント数?", "リクルートポイント"),
        limited_labels=("ホットペッパーグルメ限定ポイント", "期間限定ポイント", "サイト限定ポイント"),
        linked_labels=(("Ponta", "Ponta ?ポイント"), ("d Point", "d ?ポイント")),
        follow_links=({"text_any": ["ポイント履歴を見る"], "why": "points history"},),
        note="Hot Pepper points are kept in the Recruit ID account, shared with other Recruit services. "
             "Points limited to one service work only there. Linked Ponta or d Points are listed apart.",
    ),
    "opentable": Program(
        name="Dining Points",
        start_url="https://www.opentable.com/rewards",
        guide_url="https://help.opentable.com/s/article/otregulars?language=en_US",
        hosts=("www.opentable.com", "opentable.com"),
        labels=("Points balance", "Available points", "Your points", "Dining Points",
                r"You have(?=\s+[\d,]+\s+(?:dining\s+)?points)"),
        follow_links=(
            {"text_any": ["Learn more"], "href_contains": "/rewards/regulars", "why": "membership progress"},
        ),
        note="The numbers beside rewards are prices, not the balance. An account without completed "
             "bookings can show no balance at all: say none is shown, not zero. "
             "Expiry rules differ by country: report only a date shown on the page.",
    ),
}

_UNIT = r"(?:pts?\b|p\b|points?\b|ポイント)"
_AMOUNT = r"(\d{1,3}(?:,\d{3})+|\d+)"
# The number may not run on into a date, a share or a length of time.
_NOT_POINTS = r"(?![\d,]*\s*(?:[/.年月日%％-]|days?\b|months?\b|years?\b|か月|ヶ月))(?!\d)"
# Points not in the balance: still to come, limited, spent or expired.
_NOT_BALANCE = "".join(rf"(?<!{word})" for word in (
    "[A-Za-z]", "予定", "限定", "獲得", "利用済み", "pending ", "used ", "expired ", "earn "))
_EXPIRY = re.compile(r"有効期限|期限|expir|valid until", re.I)
_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATES = (
    (re.compile(r"(\d{4})\s*[/年.-]\s*(\d{1,2})\s*[/月.-]\s*(\d{1,2})\s*日?"), (0, 1, 2)),
    (re.compile(_MONTH + r"\s+(\d{1,2}),?\s+(\d{4})", re.I), (2, 0, 1)),
    (re.compile(r"(\d{1,2})\s+" + _MONTH + r",?\s+(\d{4})", re.I), (2, 1, 0)),
)


def _number(text):
    return int(text.replace(",", ""))


def _labelled(text, labels):
    """The one amount directly after the first label that has any. Two different ones give None."""
    for label in labels:
        found = {_number(m) for m in re.findall(
            rf"{_NOT_BALANCE}{label}\s*[:：]?\s*{_AMOUNT}{_NOT_POINTS}", text, re.I)}
        if found:
            return found.pop() if len(found) == 1 else None
    return None


def _expiry_date(line):
    """(ISO date, the line without it). Numeric dates that do not start with the year are ambiguous."""
    for pattern, order in _DATES:
        if m := pattern.search(line):
            parts = [_MONTHS.get(m.groups()[i][:3].lower()) or int(m.groups()[i]) for i in order]
            try:
                return date(*parts).isoformat(), line[:m.start()] + " " + line[m.end():]
            except ValueError:
                return None, line
    return None, line


def _expiring(lines):
    """Amounts by expiry date, from lines that name an expiry. The amount is None when the line has none."""
    out = {}
    for index, line in enumerate(lines):
        if not _EXPIRY.search(line):
            continue
        day, rest = _expiry_date(line)
        if not day:
            continue
        amounts = re.findall(rf"{_AMOUNT}\s*{_UNIT}", rest, re.I)
        amount = _number(amounts[0]) if len(amounts) == 1 else None
        # Ikyu stacks each kind of point as its name, its amount and its expiry.
        if not amounts and index > 1 and re.fullmatch(_AMOUNT, lines[index - 1]) and lines[index - 2].endswith("ポイント"):
            amount = _number(lines[index - 1])
        if (day, amount) not in out:
            out[day, amount] = {"points": amount, "expiry": day}
    return sorted(out.values(), key=lambda item: item["expiry"])


def parse_program(program, lines):
    """Labelled balances and expiry dates of one page. Unknown fields stay None."""
    text = "\n".join(lines)
    linked = {name: _labelled(text, (label,)) for name, label in program.linked_labels}
    return {
        "balance": _labelled(text, program.labels),
        "limited_balance": _labelled(text, program.limited_labels),
        "linked_balances": {name: value for name, value in linked.items() if value is not None},
        "expiring": _expiring(lines),
    }
