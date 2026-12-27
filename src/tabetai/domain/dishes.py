"""Recommended-dish extraction from review and shop text.

Only explicit evidence counts: a dish named next to 招牌/名物/看板/
人気/おすすめ/必點/受好評 wording. Never invent a signature dish.
"""
import re

_PATTERNS = [
    # 當季水果調酒是招牌 / 百香果調酒受好評 / X必點
    re.compile(r"([\w\u4e00-\u9fffぁ-んァ-ヶー・]{2,16}?)(?:是|為)?(?:招牌|名物|看板メニュー|看板|必點|必吃|必点|必吃)"),
    re.compile(r"([\w\u4e00-\u9fffぁ-んァ-ヶー・]{2,16}?)(?:受好評|大受好評|好評|人気|大人気)"),
    # 招牌是X / おすすめはX / 名物はX
    re.compile(r"(?:招牌|名物|看板|おすすめ|人気メニュー)(?:是|為|は|：|:)\s*([\w\u4e00-\u9fffぁ-んァ-ヶー・]{2,16})"),
    # 「X」が人気 / 『X』おすすめ
    re.compile(r"[「『]([^」』]{2,20})[」』](?:が|は)?(?:人気|おすすめ|名物|看板)"),
]
_STOP = ("氛圍", "氣氛", "服務", "店內", "這間", "這家", "世界", "冠軍", "調酒師", "老字號", "隱藏", "正宗", "新鮮", "季節", "當季")


def recommended_dishes(texts, limit=3):
    """Dish names explicitly praised in the given texts, in order."""
    found = []
    for text in texts or []:
        if not text:
            continue
        for pat in _PATTERNS:
            for m in pat.finditer(str(text)):
                dish = re.sub(r"(特別|非常|十分|很)$", "", m.group(1).strip(" 、，。・"))
                if len(dish) < 2 or dish in found:
                    continue
                if any(dish.startswith(s) and len(dish) <= len(s) + 2 for s in _STOP):
                    continue
                found.append(dish)
                if len(found) >= limit:
                    return found
    return found
