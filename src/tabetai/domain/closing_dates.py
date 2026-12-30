"""The dates a page says a shop is closed on, such as those of the new year.

They stand in free notes, so only a date whose own words say closed is read. A date for one meal, with opening
times or with an open end says nothing here."""

from datetime import date, timedelta
from functools import lru_cache
import re
import unicodedata

_D = (r"(?:(?:(?P<y{0}>20\d\d)年\s*)?(?:(?P<m{0}>\d{{1,2}})月\s*)?(?P<d{0}>\d{{1,2}})日"
      r"|(?<![\d:/.])(?:(?P<Y{0}>20\d\d)/)?(?P<M{0}>1[0-2]|0?[1-9])/(?P<D{0}>3[01]|[12]\d|0?[1-9])(?![\d/:])"
      r"|(?P<n{0}>元日|元旦|大晦日))"
      r"(?:\s*\((?:星期|週|周)?(?P<w{0}>[一二三四五六日月火水木金土])[^()\d]{{0,4}}\))?")
_ITEM = re.compile(_D.format("a") + r"(?:\s*(?:[~〜\-–—至到]|から|より)\s*" + _D.format("b") + ")?")
_HEAD = re.compile(r"(?:(20\d\d)年)?\s*(\d{1,2})月\s*:")  # "2027年2月:" before the days of that month
_BETWEEN = re.compile(r"[\s、,・和及與与]*")
_SECTION = re.compile(r"\s*(?:店休日?|定休日?|公休日?|休業日|休业日)")
_SHUT = re.compile(r"休業|休业|店休|(?<!不)定休|公休|休館|休馆|休息|お休み|休み|[暫暂]停[營营]業|停止[營营]業|暂停营业|假期|휴무|closed")
_NOT_SHUT = re.compile(r"\d:\d\d|早餐|午餐|晚餐|ランチ|ディナー|[朝昼夜]|lunch|dinner|[營営营][業业]|除|場合|以外|無休")
_TABLE_DAY = re.compile(r"[월화수목금토일a-z]\($")  # "금(1/1) 휴무" is a row of a week and stays one
_OPEN_END = re.compile(r"\s*(?:から|より|起|まで|為止|为止)")
_GONE = re.compile(r"(20\d\d)年\s*(\d{1,2})月\s*(\d{1,2})日\s*(?:をもって|をもちまして|に|起)?\s*(?:閉店|閉業|廃業|歇業|結束[營营]業)")
_NEW_YEAR = re.compile(r"年末|年始|年初|跨年|新年")
_DAYS = {**dict(zip("月火水木金土日", range(7))), **dict(zip("一二三四五六", range(6)))}
_NAMED = {"元日": (1, 1), "元旦": (1, 1), "大晦日": (12, 31)}
_LONGEST = timedelta(days=45)
_SOON = timedelta(days=120)  # a date without a year may be an old note, so only a near one is believed


def _clauses(text, field):
    """(clause, whether it belongs to a list of closing days, the mark before it)."""
    text = unicodedata.normalize("NFKC", text).lower()
    for index, section in enumerate(text.split("■")):
        listed = bool(_SECTION.match(section)) if index or not field else True
        marks = ["■" if index else "", *re.split(r"([※。《》\n◆!?*])", section)]
        for number in range(1, len(marks), 2):
            yield marks[number], listed and number == 1, marks[number - 1]


def _groups(clause):
    """Dates that share one statement, as (matches, words before, words after)."""
    items, groups = list(_ITEM.finditer(clause)), []
    for item in items:
        if groups and _BETWEEN.fullmatch(clause[groups[-1][-1].end():item.start()]):
            groups[-1].append(item)
        else:
            groups.append([item])
    for index, group in enumerate(groups):
        start = groups[index - 1][-1].end() if index else 0
        end = groups[index + 1][0].start() if index + 1 < len(groups) else len(clause)
        yield group, clause[start:group[0].start()], clause[group[-1].end():end]


def _says_closed(group, before, after, listed):
    before = re.split(r"\d:\d\d", before)[-1][-16:]
    words = _SHUT.sub("", before + " " + after)
    if _NOT_SHUT.search(words) or _OPEN_END.match(after) and not (group[-1]["db"] or group[-1]["Db"]):
        return False
    return listed or bool(_SHUT.search(before) or _SHUT.search(after))


def _span(item, year, month, today):
    """(first, last, year, month) of one item, the last two for the days after it, or None."""
    ends = []
    for side in "ab":
        named = _NAMED.get(item["n" + side])
        y, m, d = ((None, *named) if named else (item["y" + side] or item["Y" + side], item["m" + side] or item["M" + side],
                                                 item["d" + side] or item["D" + side]))
        if d:
            month = int(m) if m else month
            if not month:
                return None
            ends.append((int(y) if y else None, month, int(d), item["w" + side]))
    first, last = ends[0], ends[-1]
    stated = first[0] or last[0] or year
    for start in ([first[0] or (last[0] - (first[1] > last[1]) if last[0] else year)] if stated else range(today.year - 1, today.year + 2)):
        try:
            a = date(start, *first[1:3])
            b = date(last[0] or start + (last[1:3] < first[1:3]), *last[1:3])
        except ValueError:
            return None
        if stated or b >= today - _LONGEST:  # a list can still name a day that has just passed
            break
    wrong = any(end[3] and _DAYS[end[3]] != day.weekday() for end, day in ((first, a), (last, b)))
    if wrong or not a <= b <= a + _LONGEST or not stated and a > today + _SOON:
        return None
    return a, b, b.year if stated else None, month


@lru_cache(maxsize=512)
def _read(text, field, today):
    """(closed dates, the text without the statements that were read)."""
    found, rest = set(), []
    for clause, listed, mark in _clauses(text, field):
        head = _HEAD.search(clause)
        year, month = (int(head[1]) if head[1] else None, int(head[2])) if head else (None, None)
        clause, left, at = _HEAD.sub(" ", clause) if head else clause, "", 0
        for group, before, after in _groups(clause):
            spans, closed = [], _says_closed(group, before, after, listed)
            for item in group:
                if span := _span(item, year, month, today):
                    year, month = span[2:]
                    spans.append(span)
            if closed and len(spans) == len(group):
                found.update(a + timedelta(days=n) for a, b, *_ in spans for n in range((b - a).days + 1))
                if not _TABLE_DAY.search(before):
                    left += clause[at:group[0].start()] + " "
                    at = group[-1].end()
        rest.append(mark + left + clause[at:])
    return tuple(sorted(day for day in found if day >= today)), "".join(rest)


def closing_dates(text, *, field=False, today=None):
    """The closed dates from `today` on. `field` is set for the text of a closing-day field."""
    return _read(text, field, today or date.today())[0] if isinstance(text, str) and text else ()


def without_closing_dates(text, today=None):
    """`text` without the closed dates that `closing_dates` reads."""
    return _read(text, False, today or date.today())[1]


def closed_down(text, *, today=None):
    """Whether a page says the shop closed for good on a full date that has passed: "2023年12月31日閉店"."""
    for end in _GONE.finditer(unicodedata.normalize("NFKC", text)) if isinstance(text, str) else ():
        try:
            if date(*map(int, end.groups())) < (today or date.today()):
                return True
        except ValueError:
            continue
    return False


_SHUT_NAME = re.compile(r"[【\[(（〔《<＜]\s*(?:[^】\])）〕》>＞]{0,8}(?:閉店|閉業|閉鎖|長期休業|休業中|歇業|停業|結業|歇业|停业|结业|관?폐업|영업\s?종료|휴업)[^】\])）〕》>＞]{0,8}"
                        r"|(?:permanently |temporarily |now )?closed(?: permanently| down| for good)?)\s*[】\])）〕》>＞]"
                        r"|[※＊*]\s*(?:閉店|閉業|休業中|已歇業|已停業)|\bpermanently closed\b", re.I)


def shut_by_name(name):
    """Whether a shop's own listed name says that it is gone: 【閉店】, (폐업), "(Permanently closed)"."""
    return bool(isinstance(name, str) and _SHUT_NAME.search(unicodedata.normalize("NFKC", name)))


def closes_at_new_year(text, *, field=False, today=None):
    """Whether, near the new year, a page says it closes then without giving a date that could be read."""
    today = today or date.today()
    if not isinstance(text, str) or not (today.month == 12 or (today.month, today.day) <= (1, 7)) or closing_dates(text, field=field, today=today):
        return False
    return any(_NEW_YEAR.search(clause) and not _ITEM.search(clause) and (listed or _SHUT.search(clause))
               for clause, listed, _ in _clauses(text, field))
