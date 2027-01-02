"""Conservative restaurant spend normalization. Never infer spend from menu items."""
from dataclasses import dataclass
import math
import re
import unicodedata

from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.domain.platforms import DEFAULT, facts


@dataclass(frozen=True)
class Spend:
    provider: str
    market: str
    currency: str | None
    meal: str | None
    field: str
    kind: str
    low: float | None = None
    high: float | None = None
    label: str = ""

    def overlaps(self, minimum=None, maximum=None):
        return overlaps(self.low, self.high, minimum, maximum)

    def budget_price(self, ceiling):
        """Only classify a range when the known bounds settle the question."""
        if self.high is not None and self.high <= ceiling:
            return self.high
        if self.low is not None and self.low > ceiling:
            return self.low
        return None

    @property
    def estimate(self):
        """A descriptive proxy for bounded restaurant budgets, in major local units."""
        if self.kind in ("amount", "range") and self.low and self.high:
            return (self.low + self.high) / 2
        return None


def positive(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


def overlaps(low, high, minimum, maximum):
    """Unknown, zero and contradictory observations cannot exclude a venue."""
    if positive(low) and positive(high) and low > high:
        return True
    return not ((minimum is not None and positive(high) and high < minimum)
                or (maximum is not None and positive(low) and low > maximum))


_SYMBOLS = {"€": "EUR", "£": "GBP", "฿": "THB", "₩": "KRW", "円": "JPY", "원": "KRW",
            "NT$": "TWD", "HK$": "HKD", "US$": "USD", "CA$": "CAD", "CAN$": "CAD", "C$": "CAD",
            "A$": "AUD", "AU$": "AUD", "NZ$": "NZD", "S$": "SGD", "R$": "BRL",
            "₹": "INR", "₺": "TRY", "บาท": "THB", "₡": "CRC", "Kč": "CZK", "Ft": "HUF",
            "Rp": "IDR", "RM": "MYR", "S/": "PEN", "zł": "PLN", "QR": "QAR",
            "lei": "RON", "₫": "VND", "⃁": "SAR"}
_NUM = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"


def normalize_price(row, market, meal=None, provider=None):
    """Keep open ends, ordinal labels, and ambiguous observations out of numeric trials."""
    src = provider or row.get("provider") or ""
    rule = facts(src)
    model = rule.price_model
    currency = MARKET_DIRECTORY.get(market, (None, None))[1]
    field, label, scope = "", "", None

    def result(kind, low=None, high=None):
        return Spend(src, market, currency, scope, field, kind, low, high, label)

    if row.get("market") and row["market"] != market:
        return result("wrong_market")
    if not currency:
        return result("unknown_market")
    if rule.price_market and market != rule.price_market:
        return result("wrong_market")
    if model == "package":
        field = "price_amount"
        amount = row.get(field)
        label = str(row.get("price_range") or "")
        if (row.get("price_currency") or row.get("currency") or currency) != currency:
            return result("currency_conflict")
        if not positive(amount) or row.get("price_basis") not in ("from", "person"):
            return result("missing")
        if row.get("price_basis") == "person":
            return result("amount", amount, amount)
        return result("lower", low=amount)
    if model == "meal_bounds" and meal in ("lunch", "dinner"):
        field, scope = "price_" + meal, meal
        if field in row:
            pair = row[field]
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                return result("invalid")
            low, high = pair
            if positive(low) and positive(high):
                return result("range", low, high) if low <= high else result("invalid")
            if positive(low):
                return result("lower", low=low)
            if positive(high):
                return result("upper", high=high)
            return result("missing")
    if rule.price_market == "JP" and meal in ("lunch", "dinner"):
        field = "budget_" + meal
        label = str(row.get(field) or "").strip()
        scope = meal
        if not label and meal == "lunch" and row.get("budget_lunch_low"):
            field, label = "budget_lunch_low", str(row["budget_lunch_low"]) + "+"
    if model in ("price_bounds", "budget_band", "budget_bounds") and not label:
        prefix = "price_" if model == "price_bounds" else "budget_"
        low, high = row.get(prefix + "min"), row.get(prefix + "max")
        field = prefix + "min/max"
        label = str(row.get("price_range") or row.get("price_text") or "")
        if positive(low) or positive(high):
            # Foreign marks override numeric fields derived from the same text.
            marker = re.search(r"(?<![A-Z])[A-Z]{3}(?![A-Z])", label)
            if marker and marker[0] != currency:
                return result("currency_conflict")
            for mark in sorted(_SYMBOLS, key=len, reverse=True):
                if mark in label:
                    if _SYMBOLS[mark] != currency:
                        return result("currency_conflict")
                    break
            if not positive(high):
                return result("lower", low=low)
            if not positive(low):
                return result("upper", high=high)
            if low > high:
                return result("invalid")
            if model == "budget_band" and low == high:
                return result("boundary")
            return result("amount" if low == high else "range", low, high)
        if low is not None or high is not None:
            return result("invalid")
        label = ""
    if rule.price_market == "JP" and scope and not label and model != "budget_bounds":
        return result("missing")
    if not label:
        scope = None
        if model == "none":
            return result("missing")
        if model == "ordinal_id":
            field = "price_range_id"
            label = str(row.get(field) or row.get("price_text") or "")
            return result("ordinal" if label else "missing")
        if model == "guest_text":
            field = "guest_price_text" if row.get("guest_price_text") else "price_text"
        elif model in ("budget_band", "meal_bounds"):
            field = "price_text"
        elif model == "price_bounds" and not row.get("price_range"):
            field = "price_text"
        else:
            field = "price_range"
        label = str(row.get(field) or "").strip()
    if not label or label in ("-", "—", "－"):
        return result("missing")
    # A dollar tag alone is ordinal. A separately printed local band is usable.
    if market == "ID" and model == "ordinal":
        match = re.fullmatch(r"\$+\s*\(Rp\s*([0-9]{1,3}(?:\.[0-9]{3})+)\s*[-–]\s*([0-9]{1,3}(?:\.[0-9]{3})+)\)", label)
        if match:
            lo, hi = (int(v.replace(".", "")) for v in match.groups())
            return result("range", lo, hi) if 0 < lo <= hi else result("invalid")
    if model == "ordinal" or re.fullmatch(r"[$€£¥฿₩]+", label):
        return result("ordinal")
    if model == "meal_bounds":
        # Joined lunch and dinner labels lose the position of an absent meal.
        return result("meal_ambiguous")
    if rule.price_market != market and model not in ("budget_band", "guest_text"):
        return result("unsupported")
    text = unicodedata.normalize("NFKC", label).strip()
    if market == "ID" and model == "guest_text":
        match = re.fullmatch(r"Rp\s*(\d{1,3})[–-](\d{1,3})K", text)
        if match:
            lo, hi = (int(v) * 1000 for v in match.groups())
            return result("range", lo, hi) if 0 < lo <= hi else result("invalid")
    if market == "TH":
        text = text.replace("มากกว่า", "≥").replace("ต่ำกว่า", "≤").replace("ไม่เกิน", "≤")
    if text.endswith(("以下", "以上")):
        text = ("≤" if text.endswith("以下") else "≥") + text[:-2]
    text = re.sub(r"(?i)^(below|under|up to)\s*", "≤", text)
    text = re.sub(r"(?i)^(above|over)\s*", "≥", text)
    text = re.sub(r"(?i)\s+to\s+", "-", text)
    text = re.sub("[–—〜~]", "-", text).replace(">", "≥").replace("<", "≤")
    symbols = {**_SYMBOLS, currency: currency}
    if market in ("JP", "CN"):
        symbols["¥"] = currency
    if market in ("DK", "NO", "SE", "IS"):
        symbols.update({"kr.": currency, "kr": currency})
    if market in ("CH", "LI"):
        symbols.update({"Fr.": currency, "Fr": currency})
    if market == "GT":
        symbols["Q"] = currency
    if currency == "USD" or model == "local_dollar":
        symbols["$"] = currency
    explicit = False
    for mark in sorted(symbols, key=len, reverse=True):
        if mark in text:
            if symbols[mark] != currency:
                return result("currency_conflict")
            text = text.replace(mark, "")
            explicit = True
    if not explicit and rule.price_market != market:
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
    # OpenTable lists bands. A lone boundary may have lost its localized
    # "and over" qualifier in the display formatter. Never use it as a bill.
    if model == "budget_band" and not b:
        return result("boundary")
    return result("range" if hi and hi != lo else "amount", lo, hi or lo)


def listing_spend(row, meal, market=None):
    """Use only the serving platform's price in the requested market."""
    provider = row.get("provider") or (row.get("reputation") or {}).get("source")
    market = market or row.get("market")
    if provider and market:
        return normalize_price(row, market, meal, provider)
    return None


def budget_fields(price, ceiling):
    """Keep unknown amounts distinct from known prices inside the budget."""
    if price is None:
        return {"budget_status": "unknown"}
    return {"budget_status": "over" if price > ceiling else "within", "budget_price": price,
            "over_budget": price > ceiling}


def budget_observation(row, meal, market, ceiling, course=None):
    """Use the selected course or a decisive listing bound, never a single menu item."""
    market = market or row.get("market") or "JP"
    spend = listing_spend(row, meal, market)
    if spend is None and market == "JP":
        spend = normalize_price(row, market, meal, DEFAULT)
    price = spend.budget_price(ceiling) if spend else None
    if course and course.get("source") != "menu_fallback" and positive(course.get("price_jpy")):
        price = course["price_jpy"]
    return spend, price


def with_detail_price(row, info, market, meal):
    """Fill the competing venue only. Keep the listing and comparison pool intact."""
    if info.get("_enrich_failed") or info.get("market") not in (None, market):
        return row
    provider = row.get("provider") or (row.get("reputation") or {}).get("source")
    if not provider or info.get("provider") not in (None, provider):
        return row
    listed = normalize_price(row, market, meal, provider)
    if listed.kind != "missing":
        return row
    model = facts(provider).price_model
    if model == "guest_text":
        keys = ("guest_price_text", "price_text")
    elif model == "meal_bounds":
        keys = ("price_" + meal,)
    elif model == "budget_bounds":
        keys = ("price_range", "budget_min", "budget_max")
    elif facts(provider).price_market == "JP":
        keys = ("budget_" + meal,)
    else:
        return row
    updated = {**row, **{k: info[k] for k in keys if info.get(k) is not None}}
    detail = normalize_price(updated, market, meal, provider)
    return updated if detail.low or detail.high else row


def filter_search(result, options):
    """Apply the same final local-currency check to live, cached and fallback lists."""
    minimum = getattr(options, "budget_min", None)
    maximum = getattr(options, "budget_max", None)
    lunch = getattr(options, "max_lunch_budget", None)
    if not isinstance(result, dict) or not isinstance(result.get("results"), list):
        return result
    if minimum is None and maximum is None and lunch is None:
        return result
    market = options.market
    provider = result.get("provider") or options.provider
    kept = []
    for row in result["results"]:
        source = row.get("provider") or provider
        period = getattr(options, "meal", None) or ("dinner" if row.get("budget_dinner") else "lunch")
        spend = normalize_price(row, market, period, source)
        if not spend.overlaps(minimum, maximum):
            continue
        if lunch and not normalize_price(row, market, "lunch", source).overlaps(None, lunch):
            continue
        kept.append(row)
    return dict(result, results=kept, count=len(kept), budget_currency=MARKET_DIRECTORY[market][1])


def states_spend(provider, text):
    """Whether this is an amount per guest. A price level ($$), a package or a menu says something else."""
    return (isinstance(text, str) and any(char.isdigit() for char in text)
            and facts(provider).price_model not in ("ordinal", "ordinal_id", "package", "none"))


# Comparative affordability must not reuse budget-estimate proxies, menu-item
# prices, or a country/currency guessed for display. An adapter can retain these
# qualifiers only when they actually occur in its existing price observation.
def comparable_spend(row, meal, market):
    """A bounded per-person meal/course observation with explicit comparability."""
    from tabetai.domain.review_observation import branch_key, exact_date
    if (row.get("market") != market or meal not in ("lunch", "dinner")
            or row.get("price_meal") != meal or row.get("price_basis") != "person"
            or row.get("price_portion") not in ("meal", "course")
            or row.get("price_tax_basis") not in ("included", "excluded")
            or row.get("price_fee_basis") not in ("included", "excluded", "none")
            or not (branch := branch_key(row))
            or not (day := exact_date(row.get("price_observed_on")))):
        return None
    spend = listing_spend(row, meal, market)
    currency = row.get("price_currency") or row.get("currency")
    if (not spend or spend.currency != currency or row.get("currency") not in (None, currency)
            or spend.meal not in (None, meal)
            or spend.kind not in ("amount", "range") or not positive(spend.low)
            or not positive(spend.high) or spend.low > spend.high):
        return None
    return dict(branch=branch, source=spend.provider, market=market, currency=currency,
                meal=meal, portion=row["price_portion"], tax=row["price_tax_basis"],
                fee=row["price_fee_basis"], basis=facts(spend.provider).price_model,
                low=spend.low, high=spend.high, observed_on=str(day))


def comparable_price_positions(rests):
    """Only identify a lowest range if it is below every other comparable range.

    Require at least three independently identified venues on the same basis,
    source and observation day. No midpoint, raw rating, or inferred CP score.
    """
    from collections import defaultdict
    from tabetai.domain.review_observation import branch_key, exact_date
    cohorts = defaultdict(list)
    for row in rests:
        item = row.get("comparable_spend")
        if not isinstance(item, dict):
            continue
        source, market, code = (item.get(k) for k in ("source", "market", "currency"))
        branch = branch_key(row) or branch_key(row.get("place") or {})
        if (not branch or item.get("branch") != branch or source != row.get("provider")
                or market != row.get("market") or not isinstance(market, str) or market not in MARKET_DIRECTORY
                or code != MARKET_DIRECTORY[market][1]
                or item.get("meal") not in ("lunch", "dinner")
                or item.get("portion") not in ("meal", "course")
                or item.get("tax") not in ("included", "excluded")
                or item.get("fee") not in ("included", "excluded", "none")
                or item.get("basis") != facts(source).price_model
                or item.get("basis") in ("none", "ordinal", "ordinal_id")
                or not exact_date(item.get("observed_on"))
                or not positive(item.get("low")) or not positive(item.get("high"))
                or item["low"] > item["high"] or type(row.get("rank")) is not int):
            continue
        key = tuple(item[k] for k in ("source", "market", "currency", "meal",
                                      "portion", "tax", "fee", "basis", "observed_on"))
        cohorts[key].append((row["rank"], item))
    result = {}
    for group in cohorts.values():
        # Duplicate branch/rank evidence cannot inflate the denominator.
        if len(group) < 3 or len({item["branch"] for _, item in group}) != len(group):
            continue
        if len({rank for rank, _ in group}) != len(group):
            continue
        for rank, item in group:
            if all(item["high"] < peer["low"] for other, peer in group if other != rank):
                result[rank] = {**item, "n": len(group)}
    return result
