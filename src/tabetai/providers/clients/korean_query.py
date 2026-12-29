"""Turn a place and a cuisine in any language into the Korean words Korean platforms search by."""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"\S+")

# Korean map searches are strongest with Korean place and cuisine words.
_PLACE_ALIASES = {
    "seoul forest": "서울숲", "서울숲": "서울숲", "서울의숲": "서울숲",
    "seoul": "서울", "서울": "서울", "首爾": "서울", "首尔": "서울", "ソウル": "서울",
    "busan": "부산", "부산": "부산", "釜山": "부산", "プサン": "부산",
    "incheon": "인천", "인천": "인천", "仁川": "인천",
    "jeju": "제주", "제주": "제주", "濟州": "제주", "济州": "제주",
    "seongsu": "성수동", "성수": "성수동", "성수동": "성수동", "聖水": "성수동", "聖水洞": "성수동",
    "hongdae": "홍대", "홍대": "홍대", "弘大": "홍대",
    "myeongdong": "명동", "명동": "명동", "明洞": "명동",
    "gangnam": "강남", "강남": "강남", "江南": "강남",
    "itaewon": "이태원", "이태원": "이태원", "梨泰院": "이태원",
    "jongno": "종로", "종로": "종로", "鍾路": "종로", "钟路": "종로",
    "hongik": "홍대",
}

_CUISINE_ALIASES = {
    "sushi": "초밥", "초밥": "초밥", "스시": "초밥", "壽司": "초밥", "寿司": "초밥", "寿司屋": "초밥",
    "ramen": "라멘", "라멘": "라멘", "라면": "라면", "拉麵": "라멘", "拉面": "라멘", "ラーメン": "라멘",
    "korean bbq": "고기구이", "korean barbecue": "고기구이", "烤肉": "고기구이", "焼肉": "고기구이",
    "barbecue": "고기구이", "bbq": "고기구이", "구이": "고기구이", "고기구이": "고기구이",
    "cafe": "카페", "咖啡": "카페", "咖啡廳": "카페", "カフェ": "카페", "카페": "카페",
    "dessert": "디저트", "甜點": "디저트", "デザート": "디저트", "디저트": "디저트",
    "chicken": "치킨", "炸雞": "치킨", "치킨": "치킨",
    "noodle": "국수", "noodles": "국수", "麵": "국수", "국수": "국수",
    "korean": "한식", "韓式": "한식", "韩式": "한식", "한식": "한식", "韓国料理": "한식",
    "japanese": "일식", "日式": "일식", "일식": "일식",
    "chinese": "중식", "中式": "중식", "중식": "중식",
    "western": "양식", "西式": "양식", "양식": "양식",
    "restaurant": "맛집", "美食": "맛집", "맛집": "맛집", "餐廳": "맛집", "餐厅": "맛집",
}


def _aliases(table: dict[str, str]) -> dict[str, str]:
    return {key.casefold(): value for key, value in table.items()}


def _rewrite(text: str | None, table: dict[str, str]) -> str:
    """Replace whole place or cuisine words. A shorter alias never eats a longer name."""
    raw = (text or "").strip()
    if not raw:
        return raw
    mapped = _aliases(table)
    whole = mapped.get(raw.casefold())
    if whole:
        return whole
    rewritten = raw
    for phrase in sorted((key for key in table if " " in key), key=len, reverse=True):
        needle = phrase.casefold()
        low = rewritten.casefold()
        start = 0
        while True:
            index = low.find(needle, start)
            if index < 0:
                break
            before = low[index - 1] if index else " "
            after_at = index + len(needle)
            after = low[after_at] if after_at < len(low) else " "
            if not before.isalnum() and not after.isalnum():
                replacement = mapped[needle]
                rewritten = rewritten[:index] + replacement + rewritten[after_at:]
                low = rewritten.casefold()
                start = index + len(replacement)
            else:
                start = index + 1
    parts: list[str] = []
    last = 0
    for match in _TOKEN_RE.finditer(rewritten):
        token = match.group(0)
        parts.append(rewritten[last:match.start()])
        parts.append(mapped.get(token.casefold(), token))
        last = match.end()
    parts.append(rewritten[last:])
    return "".join(parts).strip()


def place_query(area: str | None) -> str:
    return _rewrite(area, _PLACE_ALIASES)


def cuisine_query(name: str | None) -> str:
    return _rewrite(name, _CUISINE_ALIASES)


def search_text(area: str | None, words: str | None = None) -> str:
    """Build the Korean query that map searches answer most reliably."""
    place = place_query(area)
    cuisine = cuisine_query(words) if words else ""
    if place and cuisine:
        return f"{place} {cuisine}"
    if place:
        return f"{place} 맛집"
    return cuisine
