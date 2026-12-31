"""Match a dated public menu observation to one provider identity and one food."""
from datetime import date, datetime, timezone
import re

from tabetai.domain.market_food import BUNDLED, listing_matcher

# Strict automatic promotion subset. Ambiguous variants remain in the review report.
RULES = {
    "samgyetang": r"삼계탕|[蔘參参][雞鸡][湯汤]|samgyetang",
    "tteokbokki": r"떡볶이|炒年糕|tteokbokki",
    "vanilla_latte": r"바닐라 *(?:빈 *)?(?:카페 *)?라떼|vanilla (?:bean )?latte|香草拿[鐵铁]",
    "iced_latte": r"아이스 *(?:카페 *)?라떼|\biced (?:caff[eé] )?latte\b|冰拿[鐵铁]",
    "iced_americano": r"아이스 *(?:카페 *)?아메리카노|\biced americano\b|冰美式",
    "einspanner": r"아인슈페너|einsp[aä]nner|[維维]也[納纳]奶油咖啡",
    "steak": r"\b(?:rib|sirloin|hanger|strip|flank|filet) steak\b|\bsteak[ -]frites\b",
    "milkshake": r"\bmilk ?shake\b|vanilla shake",
    "buffalo_wings": r"\bbuffalo (?:chicken )?wings\b",
    "beef_noodle_soup": r"牛肉[麵面]|beef noodle soup",
    "popcorn_chicken": r"[鹽鹹盐咸]酥[雞鸡]|popcorn chicken",
    "bubble_tea": r"珍珠奶茶|bubble tea|(?:boba|pearl) milk tea",
    "poutine": r"\bpoutine\b",
}
EXCLUDE = re.compile(r"tartare|sandwich|flavou?r|sauce|seasoning|latte art|cake|toast|pizza|cookie|ice cream|"
                     r"蛋糕|餅乾|冰淇淋|케이크|빙수|아이스크림|소스|맛 과자|不含|停售|sold out|품절", re.I)


def eligible(market, term, title):
    key = BUNDLED.identify(term, market)
    if not isinstance(title, str) or len(title) > 120 or key not in RULES or EXCLUDE.search(title):
        return False
    match = listing_matcher(term, market, for_menu=True)
    return bool(match and re.search(RULES[key], title, re.I) and match({"name": title}))


def apply(rows, market, term, entries, today=None):
    """Only fill an evidence gap. Preserve ranking and all direct live observations."""
    today = today or datetime.now(timezone.utc).date()
    for row in rows:
        previous = row.get("food_match") or {}
        if previous.get("basis") not in (None, "unverified", "listing", "base_item"):
            continue
        ident = row.get("id") or (row.get("place") or {}).get("id")
        provider = row.get("provider")
        if not ident or not provider:
            continue
        key = f"{market}/{provider}/{ident}/{term}"
        item = entries.get(key)
        if not isinstance(item, dict) or not eligible(market, term, item.get("title")):
            continue
        try:
            age = (today - date.fromisoformat(item["day"])).days
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= age < 7:
            continue
        source = row.get("url")
        if source and isinstance(source, str) and source.startswith("https://"):
            row["food_match"] = {"basis": "item", "item": item["title"], "provider": provider,
                                 "source": source, "observed": item["day"], "market": market,
                                 "food": BUNDLED.identify(term, market), "learned": True}
