"""Shared native menu document geometry and exact printed-price primitives.

Never publishes menu evidence or asserts dietary safety. All coordinates are
normalized top-left page boxes; extracted names, amounts, categories and explicit
notes retain the original text. Ambiguous/low-confidence lines stay in review.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

MIN_CONFIDENCE = 0.85
MAX_ASSET_BYTES = 30_000_000
MAX_PAGES = 30
MAX_SPANS = 10_000


@dataclass(frozen=True)
class Span:
    page: int
    text: str
    x: float
    y: float
    width: float
    height: float
    confidence: float | None = None
    pass_id: str | None = None
    line_id: str | None = None

    @property
    def right(self):
        return self.x + self.width

    @property
    def bottom(self):
        return self.y + self.height

    @property
    def cy(self):
        return self.y + self.height / 2


_CURRENCY = r"(?:USD|CAD|AUD|NZD|JPY|KRW|TWD|HKD|SGD|EUR|GBP|CNY|RMB|NT\$|HK\$|US\$|CA\$|A\$|[$¥￥₩€£]|円|元|원)"
_AMOUNT = r"(?:\d{1,3}(?:[,，]\d{3})+|\d{1,6})(?:[.．]\d{1,2})?"
_PRICE = re.compile(rf"(?:(?P<prefix>{_CURRENCY})\s*)?(?P<amount>{_AMOUNT})(?:\s*(?P<suffix>{_CURRENCY}))?\s*$", re.I)
_AMOUNT_TOKEN = re.compile(rf"(?<!\w)(?:{_CURRENCY}\s*)?{_AMOUNT}(?:\s*{_CURRENCY})?(?!\w)", re.I)
_VARIANT = re.compile(r"(?<!\w)(?:small|medium|large|regular|half|full|S|M|L|小|中|大|半份|全份|大份|小份|並|大盛|소|중|대)(?!\w)", re.I)
_EXPLICIT_NOTE = re.compile(r"(?i)(?<!\w)(?:spicy|mild|hot|vegan|vegetarian|contains|allergen|gluten.free|nuts?|dairy)(?!\w)|辣|素食|全素|蛋奶素|含|アレルギー|辛口|ベジタリアン|매운|채식|알레르기")
_CATEGORY = re.compile(r"(?i)^(?:raw bar|appetizers?\s*&\s*salads?|steaks?\s*&\s*chops?|seafood|specialties|appetizers?|starters?|mains?|main courses?|entrees?|entrées?|sides?|desserts?|drinks?|beverages?|soups?|salads?|noodles?|rice|specials?|set meals?|burgers?|pasta|pizza|sandwiches?|小菜|前菜|主食|主餐|甜點|甜品|飲料|飲品|湯品|麵類|飯類|套餐|便當|刺身|おつまみ|ドリンク|定食|麺類|デザート|主菜|메인|음료|디저트|사이드|면류|세트)$")


def _valid_span(s: Span) -> bool:
    import math
    fields = (s.x, s.y, s.width, s.height)
    return (isinstance(s.page, int) and 1 <= s.page <= MAX_PAGES
            and isinstance(s.text, str) and bool(s.text.strip()) and len(s.text) <= 1000
            and all(math.isfinite(v) for v in fields) and s.width > 0 and s.height > 0
            and min(s.x, s.y) >= -0.001 and max(s.right, s.bottom) <= 1.001
            and (s.confidence is None or (math.isfinite(s.confidence) and 0 <= s.confidence <= 1)))


def _price(text: str, bare=True):
    match = _PRICE.fullmatch(text.strip())
    if not match:
        return None
    if not bare and not (match["prefix"] or match["suffix"]):
        return None
    currency = match["prefix"] or match["suffix"]
    # Year badges on photographed menus are not bare monetary amounts.
    if not currency and re.fullmatch(r"19\d{2}|20\d{2}", match["amount"]):
        return None
    if match["prefix"] and match["suffix"] and match["prefix"].upper() != match["suffix"].upper():
        return None
    return {"amount_display": match["amount"], "currency_display": currency,
            "price_display": text.strip()}
