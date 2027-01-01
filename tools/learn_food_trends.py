#!/usr/bin/env python3
"""Learn which dishes are rising in Japan. .github/workflows/food-trends.yml runs this every week.

1. The monthly Hot Pepper Gourmet report on what people search restaurants for, against a year ago.
2. The readers of the Japanese Wikipedia article on the dish, against a year ago.
A dish needs both, or high searches in two of the last four reports.
3. The weekly Google searches in Japan. A dish far below its peak of the year is past its craze.
Only the numbers, the month and the link are kept, never the text.
"""
import argparse
from datetime import datetime, timedelta, timezone
import html
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
from google_trends import FOOD, GoogleTrends, Refused
from tabetai.application.search.dish import find_dish
from tabetai.domain.cuisines import CUISINES
from tabetai.domain.food_trends import REPORTS as REPORT, SEARCHES, adopt, current, of_peak
from tabetai.storage.food_catalog import names_of

OUT = ROOT / "editorial/food-authoring/context/food-trends-jp.json"
VIEWS = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/ja.wikipedia/all-access/user/{}/monthly/{}/{}"
SITE = "https://wikimedia.org/api/rest_v1/metrics/pageviews/aggregate/ja.wikipedia/all-access/user/monthly/{}/{}"
MONTHS = 4
PAUSE_S = 6.5  # Wikimedia answers about ten anonymous reads a minute.
_RISE = re.compile(r"「([^「」]{1,15})」[^「」]{0,25}?前年比[もは]?(\d+\.\d+)倍")


def read(url):
    """The body, or None where there is no such page."""
    for attempt in range(4):
        try:
            with urlopen(Request(url, headers={"User-Agent": "tabetai-food-trends/1.0"}), timeout=20) as answer:
                return answer.read().decode("utf-8", "replace")
        except HTTPError as error:
            if error.code == 404:
                return None
            if error.code not in (429, 503) or attempt == 3:
                raise
            time.sleep(min(65, int(error.headers.get("Retry-After") or 5 * (attempt + 1))))


def rises(page):
    """{keyword: growth over a year} that one report states."""
    text = re.sub(r"(?s)<(script|style).*?</\1>|<[^>]+>|\s+", " ", page)
    found = {}
    for word, ratio in _RISE.findall(html.unescape(text)):
        found[word] = max(float(ratio), found.get(word, 0))
    return found


def months(today, count):
    first = today.replace(day=1)
    for _ in range(count):
        first = (first - timedelta(days=1)).replace(day=1)
        yield first


def monthly(name, today):
    end = today.replace(day=1) - timedelta(days=1)
    raw = read(VIEWS.format(quote(name, safe=""), f"{end - timedelta(days=430):%Y%m}0100", f"{end:%Y%m%d}00"))
    return {row["timestamp"][:6]: row["views"] for row in json.loads(raw)["items"]} if raw else {}


def whole_site(today):
    end = today.replace(day=1) - timedelta(days=1)
    raw = read(SITE.format(f"{end - timedelta(days=430):%Y%m}0100", f"{end:%Y%m%d}00"))
    return {row["timestamp"][:6]: row["views"] for row in json.loads(raw)["items"]} if raw else {}


def add_weeks(rows, source):
    """Weekly searches in Japan for these rows. The reports stay enough when Google refuses."""
    try:
        for row in rows:
            for category in (FOOD, 0):  # Google files few searches for a rare word under food.
                row["weeks"] = [value for _, value in source.weeks(row["dish"], "JP", category)]
                if of_peak(row["weeks"]) is not None:
                    break
    except Refused as error:
        print(f"Google Trends refused ({error}). The remaining dishes are not checked against their peak.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    options = parser.parse_args()
    today, started = datetime.now(timezone(timedelta(hours=9))).date(), time.monotonic()
    found, read_reports = {}, 0
    for month in months(today, MONTHS):
        url = f"{REPORT}{month:%Y%m}"
        words = rises(read(url) or "")
        read_reports += bool(words)
        for word, ratio in words.items():
            found.setdefault(word, []).append({"searches": ratio, "month": f"{month:%Y-%m}", "url": url})
        time.sleep(1)
    if read_reports < 2:
        raise SystemExit("Fewer than two reports could be read. The last file stays as it is.")
    rows, skipped = [], []
    for word, reports in found.items():
        if max(report["searches"] for report in reports) < SEARCHES:
            continue
        genre = find_dish(word)[0] if names_of(word)[0] else None
        if genre not in CUISINES:
            skipped.append(word)
            continue
        rows.append({"dish": word, "genre": genre, "reports": reports, "views": monthly(word, today)})
        time.sleep(PAUSE_S)
    everyone = whole_site(today)
    likely = {row["dish"] for row in adopt(rows, today, everyone)["trends"]}
    add_weeks([row for row in rows if row["dish"] in likely], GoogleTrends())
    result = adopt(rows, today, everyone)
    if len(current(result, today)) != len(result["trends"]):
        raise SystemExit("A learned row would not be accepted by the program. The last file stays as it is.")
    options.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for kind in ("trends", "waiting"):
        for row in result[kind]:
            print(kind, row["dish"], row["genre"], row["month"], row["searches"], row["readers"], row["months"], "of peak", row["of_peak"])
    print("not a known dish:", *skipped)
    print(f"{read_reports} reports, {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    main()
