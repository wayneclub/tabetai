"""Read the limits a course states in its title, in Japanese or in a Chinese translation of it.

Titles have no structured dates, so only an explicit 限定 counts. A weekday that merely
earns an extra (日-木は3H飲放) does not stop anyone from booking on a Friday.
"""

import re
import unicodedata

_DAYS = "月火水木金土日"
_BREAKS = re.compile(r"[\[\]【】()<>≪≫《》「」『』★☆♪●◎■◆|]|\s{2,}")
_MONTHS = re.compile(r"(?<![\d/.])(\d{1,2})月?(?:[~-](\d{1,2}))?月(?!\d)")
_PERIOD = re.compile(r"(?<![\d/.])(\d{1,2})[月/]\d{1,2}日?~(\d{1,2})[月/](?:\d{1,2}日?|末)")
_UNTIL = re.compile(r"\d{1,2}月(?:\d{1,2}日|末)?まで")
_DATES = re.compile(r"(\d{1,2})月[\d.・,]+日限定")
_SPAN = re.compile(rf"([{_DAYS}])曜?日?[~-]([{_DAYS}])(?![{_DAYS}])")
_LIST = re.compile(rf"(?<![\d{_DAYS}])([{_DAYS}](?:[・,/]?[{_DAYS}])+)(?:曜日?)?(?=[・,/]?祝|限定)")
_HOURS = re.compile(r"(\d{1,2})(?::(\d\d)|時)[~-]翌?(\d{1,2})(?::(\d\d)|時)[^\d~]{0,6}限定")
_FROM = re.compile(r"(\d{1,2})(?::(\d\d)|時)(?:(?:(?:以降|以後|起).{0,6}|~)限定|(?:起|から)(?:可使?用|可以使用|ご?利用可))")
_BEFORE = re.compile(r"(\d{1,2})(?::(\d\d)|時)(?:まで|以前|前)(?:.{0,6}限定|(?:に|のご?|之?)?(?:入|来|來)店)")
# Tabelog translates titles by machine, so weekdays arrive in Chinese.
_CHINESE_DAY = re.compile(r"(?:週|星期|禮拜)([一二三四五六日])(?!回)")
_PARTY = re.compile(r"利用人数[::](\d+)(?:~(\d+))?名(~)?")


def _run(first, last, size):
    return [(first + i) % size for i in range((last - first) % size + 1)]


def _weekdays(part):
    if "平日" in part:
        return [] if re.search("[土日](?!日)", part.replace("平日", "")) else [0, 1, 2, 3, 4]
    if span := _SPAN.search(part):
        return sorted(_run(_DAYS.index(span[1]), _DAYS.index(span[2]), 7))
    if listed := _LIST.search(part):
        return sorted({_DAYS.index(c) for c in listed[1] if c in _DAYS})
    if re.search(rf"[{_DAYS}]{{2}}", part):  # a mix of forms: unknown is better than half of it
        return []
    return sorted({_DAYS.index(c) for c in re.findall(rf"([{_DAYS}])曜", part)})


_ENGLISH_DAYS = dict(zip(("mon", "tue", "wed", "thu", "fri", "sat", "sun"), _DAYS))
_ENGLISH = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*(?=\W|$)", re.I)
_ENGLISH_ONLY = re.compile(
    r"\b(weekdays?|weekends?(?: (?:and|&) (?:public )?holidays?)?|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*day"
    r"(?: ?(?:to|-|~|and|&) ?(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*day)?) only\b", re.I)


def _from_english(match):
    days = match[1].lower()
    if days.startswith("weekday"):
        return "平日限定"
    if days.startswith("weekend"):
        return "土日祝限定" if "holiday" in days else "土日限定"
    days = _ENGLISH.sub(lambda m: _ENGLISH_DAYS[m[1].lower()] + "曜", days)
    return re.sub(r" ?(?:to|-|~) ?", "~", re.sub(r" ?(?:and|&) ?", "・", days)) + "限定"


def _japanese_days(text):
    text = _ENGLISH_ONLY.sub(_from_english, text)
    text = re.sub(r"週(?:六日|末)", "土日", text)
    text = _CHINESE_DAY.sub(lambda m: "月火水木金土日"["一二三四五六日".index(m[1])] + "曜", text)
    text = re.sub(r"曜(?:至|到)(?=[月火水木金土日]曜)", "曜~", text)
    return re.sub(r"[及和與]?(?:國定)?假日", "祝日", text)


def terms(name, summary=None):
    """Months, weekdays, hours and party size, in the fields `course_rules` reads."""
    def plain(text):
        text = unicodedata.normalize("NFKC", text or "").replace("〜", "~").replace("–", "-")
        return re.sub(r"\s*([~-])\s*", r"\1", text)

    title, note = _japanese_days(plain(name)), plain(summary)
    rules = {}
    parts = _BREAKS.split(title)
    for part in parts:
        if start := _FROM.search(part):
            rules["start_time"] = f"{int(start[1]):02d}:{start[2] or '00'}"
        if before := _BEFORE.search(part):
            rules["end_time"] = f"{int(before[1]):02d}:{before[2] or '00'}"
        # A bracket that opens with a month span is a season label: 【11~12月/120分飲放題付】.
        if _UNTIL.search(part):  # an end says nothing about the start
            season = None
        else:
            season = _PERIOD.search(part) if "限定" in part else None
            season = season or _MONTHS.match(part)
        if not (season and season[2]) and "限定" in part and not _UNTIL.search(part):
            season = _MONTHS.search(part)
        if season and (season[2] or "限定" in part):
            first, last = int(season[1]), int(season[2] or season[1])
            if 1 <= first <= 12 and 1 <= last <= 12:
                rules["months"] = sorted(m + 1 for m in _run(first - 1, last - 1, 12))
        if "限定" not in part:
            continue
        if "months" not in rules and (dated := _DATES.search(part)) and 1 <= int(dated[1]) <= 12:
            rules["months"] = [int(dated[1])]
        if days := _weekdays(part):
            rules["weekdays"] = days
            if "祝" in part or re.search(r"祝日?の?ご?(?:利用|限定)", note):
                rules["holidays"] = True
        if hours := _HOURS.search(part):
            rules["start_time"] = f"{int(hours[1]):02d}:{hours[2] or '00'}"
            rules["end_time"] = f"{int(hours[3]):02d}:{hours[4] or '00'}"
    if party := _PARTY.search(note):
        rules["min_people"] = int(party[1])
        if not party[3]:
            rules["max_people"] = int(party[2] or party[1])
    return rules
