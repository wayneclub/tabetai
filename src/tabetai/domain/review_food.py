"""Dated review mentions, separate from listing and menu confirmation."""
from datetime import date
import re
import unicodedata

from tabetai.domain.market_food import BUNDLED

_SUSHI = re.compile(
    r"\b(?:sushi|sushis|suši|suşi|суши|суші|nigiris?|hosomaki|futomaki|uramaki|temaki)\b"
    r"|[壽寿]司|鮨|すし|スシ|스시|초밥|ซูชิ|سوشي|סושי"
)
_EXCLUDE = re.compile(
    r"\b(?:no|not|never|without|doesn.t|didn.t|don.t|wasn.t|isn.t|closed|formerly|elsewhere|"
    r"nearby|other|next door|delivery|delivered|takeout|takeaway|uber eats|used to|wish|"
    r"kein\w*|nicht|pas|sans|sin|não|sem|нет|нету)\b|"
    r"(?:sushi|nigiri)\s*(?:rice|vinegar|ginger|mat|kit|sauce|restaurant next door)|"
    r"沒|没|不供|無|没有|停售|外送|外帶|外卖|隔壁|以前|[壽寿]司[米醋]|ない|なし|없|배달|포장|ไม่มี"
)


def sushi_review_hint(dish, market, info, today):
    """Return counts only. A mention is not proof of availability or an endorsement."""
    if not dish or not market or BUNDLED.route_query(dish, market) != "sushi":
        return {}
    rows = info.get("reviews_recent")
    if not isinstance(rows, list) or info.get("_enrich_failed") or info.get("link_status"):
        return {}
    seen, dates = set(), []
    for row in rows[:5]:
        if not isinstance(row, dict):
            continue
        text = row.get("excerpt")
        stamp = row.get("date") or row.get("created_at")
        if not isinstance(text, str) or not isinstance(stamp, str):
            continue
        try:
            day = date.fromisoformat(stamp[:10])
        except ValueError:
            continue
        if not 0 <= (today - day).days <= 365:
            continue
        text = " ".join(unicodedata.normalize("NFKC", text[:400]).casefold().split())
        if text in seen or not _SUSHI.search(text) or _EXCLUDE.search(text):
            continue
        seen.add(text)
        dates.append(day)
    if not dates:
        return {}
    return {"review_food_hint": {"food": "sushi", "basis": "review_mention",
                                 "mentions": len(dates), "latest": max(dates).isoformat()}}
