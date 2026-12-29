"""Taste profile derivation and its deliberately small ranking influence.

The profile holds shares, never visits: no venue names, dates, booking
numbers or amounts. It can nudge a ranking but cannot filter anything.
"""

from datetime import date

from tabetai.domain.market_food import BUNDLED
from tabetai.domain.ranking import GENRE_CATEGORIES
from tabetai.domain.food_policy import plain

HALF_LIFE_DAYS = 180
MAX_BONUS = 5.0  # points on the 0-100 offer score
MAX_PENALTY = 3.0  # repeated bad feedback only
DISH_BONUS = 0.05  # share of the 0-1 retrieval score
MIN_VISITS = 3
# Taste patterns beyond the directory's genre filter, which stays unchanged.
CUISINES = {
    **GENRE_CATEGORIES,
    "cafe": (*GENRE_CATEGORIES["cafe"], "喫茶", "コーヒー", "珈琲", "coffee"),
    "dessert": (*GENRE_CATEGORIES["dessert"], "ケーキ", "洋菓子", "蛋糕", "パフェ", "かき氷", "刨冰", "cake"),
    "oden": ("おでん", "關東煮", "关东煮"),
    "steak": ("ステーキ", "鉄板焼", "牛排", "steak"),
    "burger": ("ハンバーガー", "バーガー", "burger"),
    "soba_udon": ("蕎麦", "そば処", "蕎麥", "うどん", "烏龍麵", "soba", "udon"),
    "tonkatsu": ("とんかつ", "豚カツ", "炸豬排", "tonkatsu"),
    "tempura": ("天ぷら", "天婦羅", "tempura"),
    "unagi": ("うなぎ", "鰻", "unagi"),
    "yoshoku": ("洋食", "ハンバーグ", "漢堡排", "オムライス", "蛋包飯"),
    "chinese": ("中華料理", "中国料理", "中餐", "四川", "広東", "飲茶", "餃子", "chinese"),
    "french": ("フレンチ", "フランス料理", "法式料理", "ビストロ", "法式小酒館", "french"),
    "southeast_asian": ("タイ料理", "泰式料理", "ベトナム", "越南料理", "エスニック", "thai", "vietnamese"),
    "curry": ("カレー", "咖喱", "咖哩", "curry"),
    "bakery": ("ベーカリー", "パン屋", "麵包", "bakery"),
    "wagashi": ("和菓子", "甘味処", "甘味處", "大福", "どら焼き", "日式甜點", "日本甜點", "wagashi"),
    "japanese_tea": ("抹茶", "ほうじ茶", "焙じ茶", "焙茶", "日本茶", "matcha", "hojicha"),
    "fruit_liqueur": ("梅酒", "果実酒", "水果酒", "ゆず酒", "柚子酒", "桃酒", "umeshu"),
}
PRICE_BANDS = ((1000, "under_1000"), (3000, "1000_2999"), (6000, "3000_5999"), (10000, "6000_9999"))


def price_band(price):
    if not price:
        return None
    return next((name for limit, name in PRICE_BANDS if price < limit), "10000_plus")


def cuisines_in(*texts):
    text = plain(" ".join(str(t or "") for t in texts))
    known = {name for name, words in CUISINES.items() if any(plain(w) in text for w in words)}
    # Match complete labels only. Short fragments in venue names are ambiguous.
    for value in texts:
        if value and (key := BUNDLED.index.get(plain(value).strip())):
            known.add(key)
    return sorted(known)


def _decay(day, today):
    return 0.5 ** (max(0, (today - date.fromisoformat(day)).days) / HALF_LIFE_DAYS)


def _shares(weights, keep=8):
    total = sum(weights.values())
    rows = sorted(weights.items(), key=lambda r: (-r[1], r[0]))[:keep]
    return {name: round(value / total, 3) for name, value in rows} if total else {}


def derive_profile(visits, today, *, excluded=()):
    """visits: {venue, date, status, cuisines, price_jpy, prefecture, people, time}."""
    skipped = {"cancelled": 0, "future": 0, "undated": 0, "duplicate": 0, "not_confirmed": 0}
    groups = {k: {} for k in ("cuisines", "price_bands", "areas", "party", "meal")}
    seen, venues, used, unclassified = set(), set(), 0, 0
    for visit in visits:
        if visit.get("status") in {"cancelled", "no_show"}:
            skipped["cancelled"] += 1
            continue
        if not visit.get("date"):
            skipped["undated"] += 1
            continue
        if date.fromisoformat(visit["date"]) >= today:
            skipped["future"] += 1
            continue
        if visit.get("status") != "visited":  # a booking alone does not prove a visit
            skipped["not_confirmed"] += 1
            continue
        key = (visit["venue"], visit["date"])
        if key in seen:
            skipped["duplicate"] += 1
            continue
        seen.add(key)
        venues.add(visit["venue"])
        used += 1
        weight = _decay(visit["date"], today)
        cuisines = [c for c in visit.get("cuisines") or [] if c not in excluded]
        unclassified += not visit.get("cuisines")

        def add(group, name, value=weight):
            if name:
                groups[group][name] = groups[group].get(name, 0) + value

        for cuisine in cuisines:
            add("cuisines", cuisine, weight / len(cuisines))
        add("price_bands", price_band(visit.get("price_jpy")))
        add("areas", visit.get("prefecture"))
        people = visit.get("people")
        add("party", None if not people else "solo" if people == 1 else "pair" if people == 2 else "group")
        clock = visit.get("time")
        add("meal", None if not clock else "lunch" if clock < "15:00" else "dinner")
    return {
        "schema_version": 2,
        "derived_at": today.isoformat(),
        "visits_analyzed": used,
        "skipped": skipped,
        "cuisine_unclassified": unclassified,
        **{k: _shares(v) for k, v in groups.items()},
        "repeat_visit_share": round(1 - len(venues) / used, 3) if used else None,
        "confidence": "low" if used < MIN_VISITS else "medium" if used < 15 else "high",
        "excluded_cuisines": sorted(excluded),
    }


class Taste:
    """Profile plus feedback, combined only at scoring time."""

    def __init__(self, profile, feedback, today):
        self.profile = profile
        # Old profiles fade instead of steering forever.
        age = (
            0.5 ** (max(0, (today - date.fromisoformat(profile["derived_at"])).days) / HALF_LIFE_DAYS)
            if profile
            else 0
        )
        self.trust = age * {"low": 0.4, "medium": 0.8, "high": 1.0}[profile["confidence"]] if profile else 0
        self.feedback, self.sensory = {}, {}
        for row in feedback:
            if row["outcome"] != "answered":
                continue
            weight = _decay(row["date"], today)
            mood = {"liked": 1, "mixed": 0, "disliked": -1, None: 0}[row["overall"]]
            mood += {True: 0.5, False: -0.5, None: 0}[row["would_return"]]
            for name in row["cuisines"]:
                self.feedback.setdefault(name, []).append(mood * weight)
            for name, value in row["sensory"].items():
                step = {"too_low": 1, "too_high": -1, "just_right": 0}[value]
                self.sensory.setdefault(name, []).append(step * weight)

    @property
    def active(self):
        return bool(self.profile or self.feedback or self.sensory)

    def bonus(self, cuisines, band=None, dims=None):
        """Bounded points with pattern-level reasons, never past visits."""
        points, reasons = 0.0, []
        if self.profile:
            share, name = max(((self.profile["cuisines"].get(c, 0), c) for c in cuisines), default=(0, None))
            if share:
                points += 3.5 * min(1, share * 2) * self.trust
                reasons.append({"code": "taste_profile_pattern", "pattern": "cuisine", "value": name})
            if band and self.profile["price_bands"].get(band, 0) >= 0.4:
                points += 0.5 * self.trust
                reasons.append({"code": "taste_profile_pattern", "pattern": "price_band", "value": band})
        for name in cuisines:
            moods = self.feedback.get(name)
            if moods:
                # Dividing by n+2 keeps one bad night to a single point.
                points += 3 * sum(moods) / (len(moods) + 2)
                reasons.append(
                    {
                        "code": "feedback_applied",
                        "pattern": "cuisine",
                        "value": name,
                        "direction": "up" if sum(moods) > 0 else "down" if sum(moods) < 0 else "neutral",
                    }
                )
        for name, steps in self.sensory.items():
            row = (dims or {}).get(name)
            lean = sum(steps) / (len(steps) + 1)
            if row and lean:
                level = (sum(row["interval"]) / 2 - 2) / 2
                points += 1.5 * lean * level
                reasons.append(
                    {
                        "code": "feedback_applied",
                        "pattern": "sensory",
                        "value": name,
                        "direction": "more" if lean > 0 else "less",
                    }
                )
        return round(max(-MAX_PENALTY, min(MAX_BONUS, points)), 2), reasons

    def dish_bonus(self, names):
        points, _ = self.bonus(cuisines_in(*names))
        return round(DISH_BONUS * points / MAX_BONUS, 4)

    def familiar(self, cuisines):
        return bool(self.profile) and any(self.profile["cuisines"].get(c, 0) >= 0.15 for c in cuisines)
