#!/usr/bin/env python3
"""Learn which dishes are rising in Taiwan, Korea or the US. .github/workflows/food-trends.yml runs this every week.

Google Trends gives the weekly searches of a word in one country. The words are the dishes in
`editorial/food-authoring/context/food-watch.json`. Dishes among this year's rising food searches are measured and printed, for a
person to list there: rolled omelette rose five times in Korea, and people cook that at home.
Korea is counted by Naver, which most people there search with. Google steps in when Naver cannot be read.
One market takes about five minutes, because Google asks for a break after quick reads.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
from google_trends import FOOD, GoogleTrends, Refused
from naver_trends import NaverTrends, Unavailable
from tabetai.domain.market_trends import MARKETS, adopt, current, growth, usual_growth, watched
from tabetai.storage.food_catalog import lexical_matches

FOLDER = ROOT / "editorial/food-authoring/context"
SEEDS = {"TW": ("", "美食"), "KR": ("", "음식"), "US": ("", "food")}
NAVER_LEVEL = 0.02  # searches against malatang, a common dish: below this a few people look like a wave
DISHES = ("dish_family:", "dish_variant:")


def new_dishes(words):
    """The words that name a known dish. Google writes 馬 刺 for 馬刺, so spaces go."""
    joined = list(dict.fromkeys("".join(word.split()) if not word.isascii() else word for word in words))
    known = lexical_matches(joined)
    dishes = [word for word in joined if any(key.startswith(DISHES) for key in known[word])]
    return dishes, [word for word in joined if word not in dishes]


def learn_naver(source):
    """{dish: weekly searches with its own peak at 100}. A dish that few people search has no numbers."""
    counted = source.weeks({dish: [dish, *row.get("searched", ())] for dish, row in watched()["KR"].items()})
    return {dish: [round(100 * value / max(weeks), 2) for value in weeks] if sum(weeks[-13:]) / 13 >= NAVER_LEVEL else []
            for dish, weeks in counted.items()}


def leads(market, source):
    """Rising words that nobody watches yet, for the person who keeps the list. Only a help: no answer is fine."""
    try:
        dishes, others = new_dishes([word for seed in SEEDS[market] for word in source.rising(seed, market)])
        return [word for word in dishes + others if word not in watched()[market]]
    except Refused:
        return []


def learn(market, source, today):
    words = [word for seed in SEEDS[market] for word in source.rising(seed, market)]
    found, unknown = new_dishes(words)
    measured, everywhere = {}, set()
    for dish in dict.fromkeys([*watched()[market], *found]):
        for category in (FOOD, 0):  # Google files few searches for a new word under food.
            measured[dish] = [value for _, value in source.weeks(dish, market, category)]
            if growth(measured[dish]):
                break
        if category != FOOD and growth(measured[dish]):
            everywhere.add(dish)
    return measured, everywhere, [word for word in unknown if word not in measured]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=MARKETS)
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    today, started = datetime.now(timezone(timedelta(hours=9))).date(), time.monotonic()
    measured, source = None, "google"
    if options.market == "KR":
        try:
            measured, everywhere, unknown, source = learn_naver(NaverTrends(today)), (), [], "datalab"
            unknown = leads("KR", GoogleTrends())
        except Unavailable as error:
            print(f"Naver cannot be read ({error}). Google counts instead.")
    try:
        if measured is None:
            measured, everywhere, unknown = learn(options.market, GoogleTrends(), today)
    except Refused as error:
        raise SystemExit(f"Google Trends refused ({error}). The last file stays as it is.")
    # Koreans search Naver less than a year ago, for almost every dish. Google shows no such fall.
    everyone = usual_growth(measured) if source == "datalab" else 1
    usable = {dish: found for dish, weeks in measured.items() if (found := growth(weeks, everyone))}
    result = adopt(options.market, measured, today, everywhere, source, everyone)
    if len(usable) * 3 < len(measured):
        raise SystemExit("Too few dishes have numbers. The last file stays as it is.")
    if len(result["trends"]) * 2 > len(usable):
        raise SystemExit("Most dishes rise at once, so the counting changed. The last file stays as it is.")
    kept = current(result, today)
    out = options.out or FOLDER / f"food-trends-{options.market.lower()}.json"
    out.write_text(json.dumps({**result, "trends": kept}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    names = {row["dish"] for row in kept}
    for dish, (quarter, parts, of_peak) in sorted(usable.items(), key=lambda item: -item[1][0]):
        print("TREND" if dish in names else "     " if dish in watched()[options.market] else "NEW? ", dish, quarter, parts, "of peak", of_peak, "all searches" if dish in everywhere else "")
    print("counted by", source, "a usual dish grew", everyone)
    print("too few searches:", *(dish for dish in measured if dish not in usable), sep=" | ")
    print("rising but not a known dish:", *unknown, sep=" | ")
    print(f"{time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    main()
