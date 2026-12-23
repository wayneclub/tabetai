"""Normalize seller restrictions from a single reserve-page menu block."""

import html
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DATE = re.compile(
    r"(?:(?P<y>\d{4})年)?(?P<m>\d{1,2})月(?P<d>\d{1,2})日"
    r"|(?P<mon>[A-Za-z]{3})[a-z]* (?P<day>\d{1,2})(?:, (?P<year>\d{4}))?"
)
_DAYS = {
    word: index
    for index, words in enumerate(
        (
            "月 一 m mon monday",
            "火 二 tu tue tuesday",
            "水 三 w wed wednesday",
            "木 四 th thu thursday",
            "金 五 f fri friday",
            "土 六 sa sat saturday",
            "日 天 su sun sunday",
        )
    )
    for word in words.split()
}
_HOLIDAYS = {"祝", "祝日", "假日", "節假日", "节假日", "hol", "holiday", "holidays"}
_MEALS = {"午餐": "lunch", "ランチ": "lunch", "lunch": "lunch", "晚餐": "dinner", "ディナー": "dinner", "dinner": "dinner"}


def _ranges(text, year):
    """Dates without a year belong to the current one: the page names every other year."""

    def point(m):
        month = m["m"] or _MONTHS.index(m["mon"].lower()) + 1
        return date(int(m["y"] or m["year"] or year), int(month), int(m["d"] or m["day"])).isoformat()

    # Replace each date first, since English dates contain the list separator.
    flat = re.sub(r"\s+", "", _DATE.sub(lambda m: point(m), text)).replace("〜", "~")
    result = []
    for part in re.split("[,、]", flat):
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d)?(~)?(\d{4}-\d\d-\d\d)?", part)
        if not m or not (m[1] or m[3]):
            raise ValueError(text)
        start, end = m[1], m[3] if m[2] else m[1]
        if start and end and end < start:
            raise ValueError(text)
        result.append((start, end))
    return result


def _weekdays(text):
    """(weekday indexes, whether holidays are included). An unknown word makes the whole rule unknown."""
    days, holidays = set(), False
    for part in re.split(r"[,、・/\s]+", re.sub(r"\s*[~〜]\s*", "~", text.lower()).strip()):
        if part in _HOLIDAYS:
            holidays = True
            continue
        ends = [_DAYS[re.sub("^(?:星期|週|周)|曜日?$", "", word)] for word in part.split("~")]
        if len(ends) > 2:
            raise KeyError(part)
        first, last = ends[0], ends[-1]
        days.update((first + i) % 7 for i in range((last - first) % 7 + 1))
    return sorted(days), holidays


def terms(block, name, year=None):
    attrs = dict(re.findall(r'data-([\w-]+)="([^"]*)"', block.partition(">")[0]))
    rules = {}
    for prefix in ("min", "max"):
        qty = attrs.get(prefix + "-order-qty", "")
        if qty.isdigit() and int(qty) and attrs.get("is-group-order") == "true":
            rules[prefix + "_people"] = int(qty)
    for prefix in ("start", "end"):
        value = attrs.get("valid-" + prefix + "-time-l", "")
        if re.fullmatch(r"\d\d:\d\d", value):
            rules[prefix + "_time"] = value
    for label, value in re.findall(r"menu-item-small-label[^>]*>([^<]*)</div>\s*([^<]+)</div>", block):
        value = unicodedata.normalize("NFKC", html.unescape(value)).strip()
        label = label.strip()
        if label in ("有效期限", "有效日期", "利用可能日", "ご予約可能日", "Valid Dates"):
            try:
                rules["date_ranges"] = _ranges(value, year or datetime.now(timezone(timedelta(hours=9))).year)
            except ValueError:
                rules["unparsed_dates"] = value
        elif label in ("星期", "曜日", "Days"):
            try:
                weekdays, holidays = _weekdays(value)
            except KeyError:
                rules["unparsed_days"] = value
                continue
            if weekdays:
                rules["weekdays"] = weekdays
            if holidays:
                rules["holidays"] = True
        elif label in ("進餐時間", "用餐时间", "食事時間", "Meals"):
            meals = {_MEALS.get(word.strip().lower()) for word in re.split("[,、]", value)}
            if len(meals) == 1 and None not in meals:
                rules["meal"] = meals.pop()
    if re.search(r"預約座位|座位預約|席のみ|席だけ|seat[s ]*only|table only", name, re.I):
        rules["seat_only"] = True
    if re.search(r"兒童|儿童|お子様|餐券|食事券|gift voucher|kids.menu", name, re.I):
        rules["non_meal"] = True
    return rules
