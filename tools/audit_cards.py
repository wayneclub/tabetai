#!/usr/bin/env python3
"""Run live searches in several situations and list what is wrong or missing on the cards.

Usage: python3 tools/audit_cards.py --market FR --area Paris --area Lyon --food crêpe --food sushi
       python3 tools/audit_cards.py --read DIR [DIR ...]

It searches each food in the first area and the first food in each other area, then tries lunch, a late
evening and a party of eight. The card languages take turns. `--provider` searches one platform alone,
which shows what a new one gives by itself.
`--read` checks saved `--out-dir` folders without a search. It only reads and never books.

`WRONG` is a defect wherever it appears. `EMPTY` is a search without a match: it says how many
places each platform gave. The exit code is 1 after either. `gap` is an empty field: open the
restaurant on its website, because it may lack the field too. The table at the end tells the two apart.
A field that one platform never fills is mostly a defect, and one that is empty now and then mostly is not.
See docs/development/new-platform.md.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import html
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ("zh-TW", "en", "ja", "ko", "zh-CN")
AT_ONCE = 2  # more makes pages time out, and their fields then look missing
TIMEOUT = 120
FAR_KM = 40
_STRINGS = json.loads((ROOT / "src/tabetai/localization/locale/strings.json").read_text(encoding="utf-8"))["I18N"]
HOURS_ROW = re.compile("<span>(?:%s)</span></span>" % "|".join(sorted({re.escape(words["hours"]) for words in _STRINGS.values()})))
SOME_DAYS = [html.escape(words["other_days"]) for words in _STRINGS.values()]  # the card then has a part of the week only
LEFTOVER = re.compile(r"\bundefined\b|\bnull\b|\{[a-z_]+\}|&(?:amp|quot|#39);|\\u[0-9a-f]{4}")

# What a full card has, and how the summary shows it.
FIELDS = {
    "address": lambda r: r.get("address"),
    "phone": lambda r: r.get("phone"),
    "photos": lambda r: len(r.get("photo_urls") or []) > 1,
    "reviews": lambda r: r.get("review_excerpts"),
    "rating": lambda r: (r.get("reputation") or {}).get("rating") or r.get("rating"),
    "hours": lambda r: r.get("hours") or r.get("_hours_shown"),  # the card also shows those of a partner
    "position": lambda r: point(r),
    "partner": lambda r: r.get("also_on"),
    "seats": lambda r: any(day.get("times") or day.get("status") in ("unavailable", "unsupported", "not_open_yet")
                           for day in (r.get("availability_7d") or [])[:1]),
}


def point(row):
    geo = (row.get("place") or {}).get("geo") or {}
    return (geo["lat"], geo["lng"]) if geo.get("lat") is not None and geo.get("lng") is not None else None


def km(a, b):
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0]))) * 111.2


def words(card):
    """The text a reader sees on a card."""
    return html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(style|script)\b.*?</\1>", " ", card, flags=re.S)))


def problems(rows, texts):
    """[(name, what is wrong)]: faults whatever the website says."""
    found = []
    points = [p for p in map(point, rows) if p]
    middle = (median(p[0] for p in points), median(p[1] for p in points)) if len(points) > 2 else None
    seen = {}
    for row, text in zip(rows, texts):
        name = row["name"]
        if any(day.get("reason") == "provider_error" for day in row.get("availability_7d") or []):
            found.append((name, "the seats could not be read (provider_error)"))
        if row.get("_week_shown") and (row.get("open_then") or {}).get("reason") == "hours_missing":
            found.append((name, "the card shows the hours of the week, but the visit was judged without any"))
        if row.get("enrich_failed"):
            found.append((name, "the page of the restaurant could not be read"))
        if left := sorted(set(LEFTOVER.findall(text))):
            found.append((name, "raw text on the card: " + ", ".join(left)))
        if middle and point(row) and (away := km(middle, point(row))) > FAR_KM:
            found.append((name, f"{away:.0f} km from the others"))
        same = (row.get("phone"), row.get("address"))
        if all(same) and same in seen:
            found.append((name, f"the same place as {seen[same]}"))
        seen.setdefault(same, name)
    return found


def gaps(row):
    return [field for field, filled in FIELDS.items() if not filled(row)]


def situations(areas, foods, day):
    """[(area, food, language, time, people)], each kind of situation once."""
    main = [(areas[0], food, "19:00", 2) for food in foods] + [(area, foods[0], "19:00", 2) for area in areas[1:]]
    other = [(areas[0], foods[0], *when) for when in (("12:00", 2), ("21:30", 2), ("19:00", 8))]
    return [(area, food, LANGUAGES[n % len(LANGUAGES)], day, time, people)
            for n, (area, food, time, people) in enumerate(main + other)]


def search(situation, market, provider, out):
    """The folder of the cards, or why there is none."""
    area, food, language, day, time, people = situation
    command = [sys.executable, str(ROOT / "tools/tabetai_cli.py"), "recommend", "--market", market, "--area", area, "--genre", food,
               "--lang", language, "--date", day, "--time", time, "--people", str(people), *(["--provider", provider] if provider else ["--also", "all"]), "--limit", "5",
               "--photos", "5", "--out-dir", str(out)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=TIMEOUT, env={**os.environ, "TABETAI_STATS": "0"})
    except subprocess.TimeoutExpired:
        return None, f"no answer within {TIMEOUT} s"
    if (out / "recommend-summary.json").exists():
        return out, None
    lines = (done.stdout.strip() or done.stderr.strip() or "no output").splitlines()
    return None, lines[-1][:300]


def received(summary):
    """What each platform gave, as "thefork 60". A search of one platform has its count in the page history."""
    found = summary.get("discovery") or {}
    slots = (found.get("coverage") or {}).get("slots") or {}
    return ", ".join(f"{name} {sum(page.get('received', page.get('added')) or 0 for page in slot.get('pages') or [])}"
                     f" ({slot.get('state', '?')})" for name, slot in slots.items()) or "nothing was asked"


def report(title, folder, table):
    """Print one search. Returns (faults, searches without a match)."""
    summary = json.loads((folder / "recommend-summary.json").read_text(encoding="utf-8"))
    rows = summary["restaurants"]
    print(f"\n== {title}: {len(rows)} cards in {summary.get('elapsed_s', '?')} s")
    cards = [(folder / f"recommend-card-{row['rank']}.html").read_text(encoding="utf-8") for row in rows]
    rows = [{**row, "_hours_shown": shown, "_week_shown": shown and not any(note in card for note in SOME_DAYS)}
            for row, card in zip(rows, cards) for shown in [bool(HOURS_ROW.search(card))]]
    texts = [words(card) for card in cards]
    if not rows:
        print(f"   EMPTY nothing matched. Received: {received(summary)}")
        return 0, 1
    wrong = problems(rows, texts)
    alone = len(((summary.get("discovery") or {}).get("coverage") or {}).get("slots") or {}) == 1  # it can have no partner
    for row in rows:
        provider, empty = row.get("provider") or "tabelog", [field for field in gaps(row) if field != "partner" or not alone]
        # A place found again counts once, and a field counts as empty only when it always was.
        table[provider][row["url"]] = table[provider].get(row["url"], set(empty)) & set(empty)
        partners = "+".join(p["provider"] for p in row.get("also_on") or [])
        print(f"{row['rank']:>2} {provider}{'+' + partners if partners else ''} | {row['name'][:40]} | {row.get('genre_primary') or '?'}"
              + (f" | gap: {', '.join(empty)} | {row.get('url')}" if empty else ""))
    for name, what in wrong:
        print(f"   WRONG {name[:40]}: {what}")
    return len(wrong), 0


def overview(table):
    print("\nEmpty fields by main platform (empty/restaurants). `!` marks a field that is never filled.")
    for provider, places in sorted(table.items()):
        count, total = Counter(field for empty in places.values() for field in empty), len(places)
        cells = [f"{field} {count[field]}/{total}{'!' if count[field] == total > 2 else ''}"
                 for field in FIELDS if count[field]]
        print(f"  {provider}: {', '.join(cells) or 'nothing empty'}")


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--market", help="two letters, such as FR")
    parser.add_argument("--area", action="append", help="repeat it for a district and a small town")
    parser.add_argument("--food", action="append", help="repeat it for a cuisine, a dish and a local dish")
    parser.add_argument("--provider", help="search this platform alone, not all of the market")
    parser.add_argument("--date", default=(date.today() + timedelta(days=14)).isoformat(), help="two weeks ahead by default")
    parser.add_argument("--keep", type=Path, help="a new folder for the cards")
    parser.add_argument("--read", type=Path, nargs="+", metavar="DIR", help="check saved cards instead of searching")
    options = parser.parse_args(arguments)
    if not options.read and not (options.market and options.area and options.food):
        parser.error("give --market, --area and --food, or --read")
    if options.keep:
        options.keep.mkdir(parents=True)  # refuses a folder that exists, so no older cards are mixed in

    table, counts = defaultdict(dict), []
    if options.read:
        for folder in options.read:
            counts.append(report(folder.name, folder, table))
    else:
        with TemporaryDirectory(prefix="tabetai-audit-") as temporary, ThreadPoolExecutor(AT_ONCE) as pool:
            base, todo = options.keep or Path(temporary), situations(options.area, options.food, options.date)
            results = pool.map(lambda job: search(job[1], options.market, options.provider, base / f"search-{job[0]}"), enumerate(todo, 1))
            for number, (situation, (folder, why)) in enumerate(zip(todo, results), 1):
                title = f"{number} " + " · ".join(map(str, situation))
                if folder:
                    counts.append(report(title, folder, table))
                else:
                    counts.append((1, 0))
                    print(f"\n== {title}\n   WRONG no cards: {why}")
                sys.stdout.flush()
    overview(table)
    faults, empty = map(sum, zip(*counts))
    print(f"{faults} wrong, {empty} empty searches")
    return 1 if faults or empty else 0


if __name__ == "__main__":
    sys.exit(main())
