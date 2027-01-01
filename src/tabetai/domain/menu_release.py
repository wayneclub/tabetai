"""Match a dated public menu observation to one provider identity and one food."""
from datetime import date, datetime, timezone
import re

from tabetai.domain.market_food import BUNDLED, listing_matcher

# Strict automatic promotion subset. Ambiguous variants remain in the review report.
RULES = {
    "sushi": r"^(?:握り寿司|寿司|鮨|sushi)$",
    "ramen": r"^(?:ラーメン|らーめん|ramen)$",
    "yakitori": r"^(?:焼鳥|焼き鳥|やきとり|yakitori)$",
    "hamburger": r"^(?:hamburger|cheeseburger|burger|smash burger)$",
    "braised_pork_rice": r"^(?:[滷魯卤鲁]肉[飯饭]|braised pork rice)$",
    "dimsum": r"^(?:點心|点心|dim sum)$",
    "chicken_rice": r"^(?:Hainanese chicken rice|海南[雞鸡][飯饭])$",
    "pad_thai": r"^(?:ผัดไทย|pad thai|phad thai)$",
    "crepe": r"^cr[eê]pe$",
    "fish_chips": r"^fish (?:and|&) chips$",
    "brunch": r"^brunch$",
    "pizza": r"^pizza$",
    "tapas": r"^tapas$",
    "peking_duck": r"^(?:北京烤[鸭鴨]|peking duck)$",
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
EXCLUDE = re.compile(r"[<>\x00-\x1f]|https?:|tartare|sandwich|flavou?r|sauce|seasoning|latte art|cake|toast|pizza|cookie|ice cream|"
                     r"蛋糕|餅乾|冰淇淋|케이크|빙수|아이스크림|소스|맛 과자|不含|停售|sold out|품절", re.I)
# Inspect text adjacent to the matched dish, not a negation of some other
# ingredient (e.g. "No sugar Iced Americano") or a flavor before the dish.
_NO_DISH = re.compile(r"(?:\b(?:no|not|without)|不(?:提供|供應|供应)|暫停供應|暂停供应|沒有|没有)\s*[:：-]?\s*$", re.I)
_NO_SERVICE = re.compile(
    r"^\s*[:：(-]?\s*(?:not available\b|unavailable\b|不供應|不供应|不提供|暫停供應|暂停供应|"
    r"없음|판매\s*종료|미판매|제공\s*안\s*함)", re.I)
_FLAVORED_PRODUCT = re.compile(
    r"^\s*(?:(?:風味|风味|口味|味)(?:\s*(?:洋芋片|薯片|餅乾|饼干|零食|糖果|調味料|调味料|醬|酱)|\s*$)"
    r"|(?:맛|풍미)\s*(?:젤리|사탕|과자|칩))")


def eligible(market, term, title):
    key = BUNDLED.route_query(term, market)
    if not isinstance(title, str) or len(title) > 120 or key not in RULES:
        return False
    if EXCLUDE.search(title) and not (key == "pizza" and title.casefold() == "pizza"):
        return False
    hit = re.search(RULES[key], title, re.I)
    if (not hit or _NO_DISH.search(title[:hit.start()]) or _NO_SERVICE.search(title[hit.end():])
            or _FLAVORED_PRODUCT.search(title[hit.end():])):
        return False
    match = listing_matcher(term, market, for_menu=True)
    return bool(match and match({"name": title}))


def apply(rows, market, term, entries, today=None, *, provider=None):
    """Only fill an evidence gap. Preserve ranking and all direct live observations."""
    today = today or datetime.now(timezone.utc).date()
    for row in rows:
        if row.get("link_status") not in (None, "", "verified"):
            continue
        previous = row.get("food_match") or {}
        if previous.get("basis") not in (None, "unverified", "listing", "base_item"):
            continue
        ident = row.get("id") or (row.get("place") or {}).get("id")
        source_provider = row.get("provider") or provider
        if not ident or not source_provider:
            continue
        key = f"{market}/{source_provider}/{ident}/{term}"
        item = entries.get(key)
        if item is None:
            prefix = f"{market}/{source_provider}/{ident}/"
            canonical = BUNDLED.route_query(term, market)
            matches = [value for path, value in entries.items() if path.startswith(prefix)
                       and "/" not in path[len(prefix):] and BUNDLED.route_query(path[len(prefix):], market) == canonical]
            item = matches[0] if len(matches) == 1 else None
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
            row["food_match"] = {"basis": "item", "item": item["title"], "provider": source_provider,
                                 "source": source, "observed": item["day"], "market": market,
                                 "food": BUNDLED.route_query(term, market), "learned": True}
