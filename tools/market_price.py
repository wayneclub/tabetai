"""Conservative restaurant spend normalization. Never infer spend from menu items."""
from dataclasses import dataclass
import re
import unicodedata

from tabetai.domain.market_directory import MARKET_DIRECTORY


@dataclass(frozen=True)
class Spend:
    provider: str
    market: str
    currency: str | None
    meal: str | None
    field: str
    kind: str
    low: int | None = None
    high: int | None = None
    label: str = ""

    @property
    def estimate(self):
        """An experimental proxy for bounded restaurant budgets, in major local units."""
        if self.kind in ("amount", "range") and self.low and self.high:
            return (self.low + self.high) / 2
        return None


_SYMBOLS = {"€": "EUR", "£": "GBP", "฿": "THB", "₩": "KRW", "円": "JPY", "원": "KRW",
            "NT$": "TWD", "HK$": "HKD", "US$": "USD", "CA$": "CAD", "C$": "CAD",
            "A$": "AUD", "AU$": "AUD", "NZ$": "NZD", "S$": "SGD", "R$": "BRL",
            "₹": "INR", "บาท": "THB"}
_LOCAL = {"JP": {"tabelog", "ikyu", "hotpepper", "tablecheck", "omakase"},
          "TW": {"inline", "ifoodie"}, "TH": {"wongnai"}, "HK": {"openrice"},
          "KR": {"catchtable"}}
_NUM = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"


def normalize_price(row, market, meal=None, provider=None):
    """Keep open ends, ordinal labels, and ambiguous observations out of numeric trials."""
    src = provider or row.get("provider") or ""
    currency = MARKET_DIRECTORY.get(market, (None, None))[1]
    field, label, scope = "", "", None

    def result(kind, low=None, high=None):
        return Spend(src, market, currency, scope, field, kind, low, high, label)

    if not currency:
        return result("unknown_market")
    if any(src in providers and market != code for code, providers in _LOCAL.items()):
        return result("wrong_market")
    if src in _LOCAL["JP"] and meal in ("lunch", "dinner"):
        field = "budget_" + meal
        label = str(row.get(field) or "").strip()
        scope = meal
        if not label and meal == "lunch" and row.get("budget_lunch_low"):
            field, label = "budget_lunch_low", str(row["budget_lunch_low"]) + "+"
    if not label:
        scope = None
        if src in ("naver", "kakao"):
            return result("missing")
        if src == "resy":
            field = "price_range_id"
            label = str(row.get(field) or row.get("price_text") or "")
            return result("ordinal" if label else "missing")
        if src == "google_maps":
            field = "guest_price_text"
        elif src in ("opentable", "catchtable"):
            field = "price_text"
        elif src == "inline" and not row.get("price_range"):
            field = "price_text"
        else:
            field = "price_range"
        label = str(row.get(field) or "").strip()
    if not label:
        return result("missing")
    if src in ("yelp", "tripadvisor") or re.fullmatch(r"[$€£¥฿₩]+", label):
        return result("ordinal")
    if src == "catchtable":
        # Joined lunch and dinner labels lose the position of an absent meal.
        return result("meal_ambiguous")
    if src not in _LOCAL.get(market, ()) and src not in ("opentable", "google_maps"):
        return result("unsupported")
    text = unicodedata.normalize("NFKC", label).strip()
    text = re.sub(r"(?i)^(below|under|up to)\s*", "≤", text)
    text = re.sub(r"(?i)^(above|over)\s*", "≥", text)
    text = re.sub(r"(?i)\s+to\s+", "-", text)
    text = re.sub("[–—〜~]", "-", text)
    symbols = {**_SYMBOLS, currency: currency}
    if market in ("JP", "CN"):
        symbols["¥"] = currency
    if market == "US" or src == "openrice":
        symbols["$"] = currency
    explicit = False
    for mark in sorted(symbols, key=len, reverse=True):
        if mark in text:
            if symbols[mark] != currency:
                return result("currency_conflict")
            text = text.replace(mark, "")
            explicit = True
    if not explicit and src not in _LOCAL.get(market, ()):
        return result("ambiguous")
    text = text.strip()
    match = re.fullmatch(rf"([≤≥-]?)\s*({_NUM})(?:\s*-\s*({_NUM})|\s*([+-]))?", text)
    if not match:
        return result("ambiguous")
    prefix, a, b, suffix = match.groups()
    lo, hi = int(a.replace(",", "")), int(b.replace(",", "")) if b else None
    if prefix and (suffix or b) or hi is not None and hi < lo:
        return result("invalid")
    if lo == 0 and not hi:
        return result("invalid")
    if prefix in ("≤", "-") or not lo:
        return result("upper", high=hi or lo)
    if prefix == "≥" or suffix:
        return result("lower", low=lo)
    if src == "inline" and ("price_min" in row or "price_max" in row) and not b:
        return result("lower", low=lo) if row.get("price_min") else result("upper", high=lo)
    return result("range" if hi and hi != lo else "amount", lo, hi or lo)
