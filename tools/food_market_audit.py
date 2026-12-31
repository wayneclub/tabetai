"""Read-only five-result trials. Report observable evidence, never archive venue payloads."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
# Independent criteria, deliberately separate from the production alias index.
CASES = {
    "JP": ("銀座", "寿司", "銀座|ginza", "寿司|壽司|鮨|sushi"),
    "TW": ("Taipei", "牛肉麵", "臺北市|台北市|taipei", "牛肉[麵面]|beef noodle"),
    "KR": ("Seoul", "삼계탕", "서울|首尔|首爾|seoul", "삼계탕|参鸡汤|蔘雞湯|samgyetang"),
    "US": ("New York", "steak", "new york|brooklyn|manhattan", r"\bsteak(?:house)?\b(?![ -]+(?:tartare?|fries|sandwich|salad|sauce)\b)|牛排"),
    "HK": ("Hong Kong", "點心", "hong kong|kowloon|香港|九龍", "點心|点心|dim ?sum"),
    "SG": ("Singapore", "Hainanese chicken rice", "singapore|新加坡", "chicken rice|海南[鸡雞][饭飯]"),
    "TH": ("Bangkok", "ผัดไทย", "bangkok|กรุงเทพ", "ph?ad ?thai|ผัดไทย"),
    "FR": ("Paris", "crêpe", "paris", "cr[eê]pe"),
    "GB": ("London", "fish and chips", "london", "fish *(and|&) *chips"),
    "AU": ("Sydney", "brunch", "sydney|the rocks nsw", "brunch"),
    "IT": ("Rome", "pizza", "roma|rome", "pizza|pizzeri"),
    "ES": ("Barcelona", "tapas", "barcelona", r"\btapas?\b"),
    "CA": ("Toronto", "poutine", "toronto", "poutine"),
    "CN": ("Beijing", "北京烤鸭", "beijing|北京", "peking duck|roast(ed)? duck|烤[鴨鸭]"),
}


EXPANSION = {
    "JP": [("銀座", "ラーメン", "ラーメン|らーめん|ramen"),
           ("銀座", "焼鳥", "焼[き]?鳥|やきとり|yakitori")],
    "TW": [("Taipei", "珍珠奶茶", "珍珠(?:奶茶|茶拿鐵|鮮奶茶)|奶茶.*珍珠|珍奶|bubble tea|(?:boba|pearl) milk tea"),
           ("Taipei", "鹽酥雞", "[鹽鹹盐咸]酥[雞鸡]|popcorn chicken"),
           ("Taipei", "滷肉飯", "[滷魯卤鲁]肉[飯饭]|braised pork rice")],
    "US": [("New York", "milkshake", "milk ?shake|vanilla shake"),
           ("New York", "Buffalo wings", "buffalo (?:chicken )?wings"),
           ("New York", "burger", r"\b(?:hamburger|cheeseburger|burger)\b")],
    "KR": [("서울", "떡볶이", "떡볶이|炒年糕|tteokbokki"),
           ("서울", "아이스 아메리카노", "아이스 *아메리카노|iced americano|冰美式"),
           ("서울", "아이스 카페라떼", "아이스 *(?:카페 *)?라떼|(?:카페 *)?라떼 *[(/]? *(?:ice|아이스)|iced? latte|冰拿[鐵铁]"),
           ("서울", "바닐라 라떼", "바닐라 *(?:빈 *)?(?:카페 *)?라떼|vanilla (?:bean )?latte|香草拿[鐵铁]"),
           ("서울", "아인슈페너", "아인슈페너|einsp[aä]nner|[維维]也[納纳](?:奶油)?咖啡")],
}


def measure(market, data, case=None):
    _, _, city, dish = case or CASES[market]
    rows = (data.get("restaurants") or data.get("results") or [])[:5]
    result = dict(count=len(rows), food=0, location=0, both=0, links=0, first=False, menu_titles=0, delivery=0, sections=0, options=0, supported=0, supported_local=0, base=0)
    for i, row in enumerate(rows):
        area, _, category = (row.get("area_genre") or "").partition("/")
        address = row.get("address") or (area if market == "JP" else "")
        labels = [row.get("name"), row.get("cuisine"), category, *(row.get("genre_tokens") or [])]
        food = any(re.search(dish, label, re.I) for label in labels if isinstance(label, str))
        location = bool(re.search(city, address, re.I))
        evidence = row.get("food_match") or {}
        title = evidence.get("basis") in {"menu", "item", "pickup_item", "delivery_item"} and bool(
            re.search(dish, evidence.get("item") or "", re.I))
        section = evidence.get("basis") == "section" and bool(re.search(dish, evidence.get("section") or "", re.I))
        option = evidence.get("basis") == "option" and bool(re.search(
            dish, f"{evidence.get('option')} {evidence.get('item')}", re.I))
        result["options"] += option
        result["base"] += evidence.get("basis") == "base_item"  # The plain drink only, so never "supported".
        result["menu_titles"] += title
        result["delivery"] += title and evidence.get("basis") == "delivery_item"
        result["sections"] += section
        result["supported"] += food or title or section or option
        result["supported_local"] += (food or title or section or option) and location
        result["food"] += food
        result["location"] += location
        result["both"] += food and location
        result["links"] += bool(row.get("url"))
        if not i:
            result["first"] = food
    result["distinct_urls"] = len({r["url"] for r in rows if r.get("url")})
    return result


def trial(market, action, case=None, *, collect=None):
    area, keyword, *_ = case or CASES[market]
    with tempfile.TemporaryDirectory() as folder:
        env = {k: v for k, v in os.environ.items() if k != "LEARN_KEY" and not k.startswith("TABETAI_") and "COOKIE" not in k.upper()}
        env.update(TABETAI_MENU_RELEASE="0", PYTHONPATH=str(ROOT / "src"), HOME=folder, TABETAI_NO_CACHE="1")
        args = [sys.executable, "-B", "-c", "from tabetai.cli import main;main()", action,
                "--market", market, "--area", area, "--keyword", keyword, "--limit", "5"]
        if action == "recommend":
            args.extend(["--also", "all", "--backup-limit", "0", "--prefetch-limit", "0",
                         "--search-pages", "1", "--availability-days", "1", "--out-dir", folder])
        start = time.monotonic()
        try:
            proc = subprocess.run(args, capture_output=True, text=True, env=env, timeout=85)
            if proc.returncode:
                return {"error": "command_failed", "exit": proc.returncode}
            summary = Path(folder) / "recommend-summary.json"
            data = json.loads(summary.read_text() if summary.is_file() else proc.stdout)
            detail = collect(market, data, case) if collect else {}
            return dict(measure(market, data, case), **detail, provider=data.get("provider"),
                        fallback=data.get("fallback_from"), seconds=round(time.monotonic() - start, 2))
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            return {"error": type(exc).__name__}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true")
    parser.add_argument("--market", action="append", choices=sorted(CASES))
    parser.add_argument("--expanded", action="store_true")
    options = parser.parse_args()
    for market in options.market or CASES:
        cases = [CASES[market]]
        if options.expanded:
            cases.extend((area, term, CASES[market][2], pattern)
                         for area, term, pattern in EXPANSION.get(market, []))
        for case in cases:
            for action in ("search", "recommend"):
                print(market, case[1], action, json.dumps(trial(market, action, case)), flush=True)
