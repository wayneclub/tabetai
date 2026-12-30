"""Dishes that more people look for than a year ago. A trend adds an idea: it never states a restaurant fact."""
from datetime import date, timedelta
from functools import lru_cache
import json
from pathlib import Path
import re

from tabetai.domain.cuisines import CUISINES

_PATH = Path(__file__).resolve().parents[1] / "knowledge/food-trends-jp.json"
_ASKED = {"流行", "話題", "趨勢", "趋势", "最近流行", "最近很紅", "trend", "trending", "トレンド", "유행",
          "popular", "熱門", "热门", "爆紅", "爆红", "人気", "인기", "요즘 유행"}
# What a rising dish answers besides the wishes that already name its cuisine.
_ALSO = {"dessert": ("sweet_break",), "sichuan": ("warming",), "mexican": ("with_drinks",)}
SEARCHES = 1.5      # restaurant searches against the same month of last year, so a winter dish in winter is no trend
READERS = 1.2       # a second, unrelated source agrees,
LASTING = 2         # or the searches were that high in two of the last four monthly reports
REPORTS = "https://www.hotpepper.jp/ggs/research/article/keyword/"
MIN_READERS = 300   # a month; below this a few readers look like a wave
OF_PEAK = 0.6       # the last weeks against the best quarter of the year: above last year is not enough
KEEP_DAYS = 45      # one missed month of learning and the trends are gone


def readers(views, today, everyone=None):
    """How much the readers of the last three whole months grew over the same months of last year, or None.

    `everyone` holds the readers of the whole site: a dish that keeps its readers while the site loses some has grown."""
    pairs, year, month = [], today.year, today.month
    for _ in range(3):
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        pairs.append((views.get(f"{year}{month:02}", 0), views.get(f"{year - 1}{month:02}", 0)))
    if any(new < MIN_READERS or not old for new, old in pairs):
        return None
    ratio = sum(new for new, _ in pairs) / sum(old for _, old in pairs)
    return round(ratio / ((readers(everyone, today) if everyone else None) or 1), 2)


def of_peak(weeks):
    """The last five weeks as a share of the best 13 weeks of the year, or None for too few searches."""
    year = weeks[-52:]
    if len(year) < 52 or year[-13:].count(0) > 1:
        return None
    best = max(sum(year[start:start + 13]) for start in range(40)) / 13
    return round(sum(year[-5:]) / 5 / best, 2)


def adopt(dishes, today, everyone=None):
    """Keep a dish that more people search restaurants for, when readers agree or when it lasts. One high month waits.

    A dish whose weekly searches (`weeks`) are far below their peak waits too. Without them nothing speaks against it."""
    trends, waiting = [], []
    for row in dishes:
        best = max(row["reports"], key=lambda report: report["searches"])
        if best["searches"] < SEARCHES:
            continue
        grown = readers(row["views"], today, everyone)
        kept = {"dish": row["dish"], "genre": row["genre"], **best, "readers": grown,
                "months": sum(report["searches"] >= SEARCHES for report in row["reports"]),
                "of_peak": of_peak(row.get("weeks") or [])}
        (trends if _confirmed(kept) else waiting).append(kept)
    order = lambda row: (-row["searches"], row["dish"])
    return {"schema_version": 1, "market": "JP", "learned": today.isoformat(),
            "expires": (today + timedelta(days=KEEP_DAYS)).isoformat(),
            "trends": sorted(trends, key=order), "waiting": sorted(waiting, key=order)}


def _confirmed(row):
    share = row.get("of_peak")  # a file from before this check has none
    return ((row["readers"] or 0) >= READERS or row["months"] >= LASTING) and (share is None or OF_PEAK <= share <= 10)


def _sound(row):
    """The file may come from the network and a dish goes to the host, so it has to look like a dish and nothing else."""
    return (re.fullmatch(r"[\u3005-\u30ff\u4e00-\u9fff]{2,15}", row["dish"]) and row["genre"] in CUISINES
            and re.fullmatch(r"20\d\d-[01]\d", row["month"]) and row["url"].startswith(REPORTS)
            and re.fullmatch(r"\d{6}", row["url"][len(REPORTS):]) and SEARCHES <= row["searches"] < 1000
            and (row["readers"] or 0) < 1000 and _confirmed(row))


def current(data, today):
    """The adopted trends, or nothing once they are out of date or look damaged."""
    try:
        learned, expires = date.fromisoformat(data["learned"]), date.fromisoformat(data["expires"])
        if data["schema_version"] != 1 or data["market"] != "JP" or not learned <= today <= expires <= (
                learned + timedelta(days=KEEP_DAYS)):
            return []
        return [row for row in data["trends"][:30] if _sound(row)]
    except (KeyError, TypeError, ValueError, AttributeError):
        return []


def latest(files, today):
    """The trends of the file that was learned last, among those that still hold."""
    usable = [data for data in files if current(data, today)]
    return current(max(usable, key=lambda data: data["learned"]), today) if usable else []


def direction(row):
    """A keyword, because the best of a whole cuisine are older restaurants that do not serve the new dish."""
    return {"keyword": row["dish"], "scope": "trend",
            "why": {key: row[key] for key in ("searches", "month", "url")}}


@lru_cache(maxsize=1)
def bundled():
    try:
        return json.loads(_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def asked(topic):
    """Whether these words ask what is popular now."""
    return " ".join((topic or "").casefold().split()) in _ASKED


def join(wish, directions, trends):
    """Put the strongest rising dish that suits the wish after the local dishes. Nothing usual is dropped."""
    genres = {row.get("genre") for row in directions}
    named = {row.get("keyword") for row in directions}
    row = next((row for row in trends if row["dish"] not in named and
                (row["genre"] in genres or wish in _ALSO.get(row["genre"], ()))), None)
    if not row:
        return directions
    local = sum(item["scope"] == "local" for item in directions)
    return [*directions[:local], direction(row), *directions[local:]]
