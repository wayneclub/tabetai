"""Replay listing-level budget experiments without changing production scoring."""
from collections import Counter
from types import SimpleNamespace
import csv
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.discovery_rank import diversify, reputation
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.domain.platforms import PLATFORMS
from tabetai.domain.spend import normalize_price
from tabetai.domain.ranking import _score
from tabetai.providers.adapters.opentable import price_bounds
from tabetai.providers.markets import route
from tabetai.providers.registry import rating_scales

# CLDR en/currencies.json, supplemented by market-specific platform labels.
# Neither an unqualified dollar nor a repeated symbol is a conversion table.
MARKS = {
    "AMD": "֏", "AZN": "₼", "BAM": "KM", "BDT": "৳", "BOB": "Bs", "CAD": "CAN$",
    "CHF": "Fr.", "EGP": "E£", "GEL": "₾", "GHS": "GH₵", "ILS": "₪", "KHR": "៛",
    "KZT": "₸", "LAK": "₭", "NGN": "₦", "PHP": "₱", "PYG": "₲", "TRY": "₺",
    "XCD": "EC$", "ZMW": "ZK", "ZAR": "R", "GIP": "£", "RWF": "RF", "KGS": "⃀", "MMK": "K", "LKR": "Rs", "MUR": "Rs", "PKR": "Rs", "HNL": "L", "FJD": "FJ$", "DKK": "kr",
}


def local_bounds(market, source, row):
    """Return a shadow classification, keeping the original amounts for comparison."""
    currency = MARKET_DIRECTORY[market][1]
    original = row["kind"], row["low"], row["high"]
    text = unicodedata.normalize("NFKC", row["label"]).strip()
    if not text or source not in ("opentable", "google_maps", "wongnai"):
        return original
    if source == "opentable" and currency != "USD" and re.match(r"^[≤≥<>]?\s*\$", text):
        return "unverified_currency", None, None
    if source == "wongnai" and market == "TH":
        text = re.sub(r"\s*(?:baht|บาท)$", "", text, flags=re.I).strip()
        under = unicodedata.normalize("NFKC", "ต่ำกว่า")
        if text.startswith(under):
            text = "≤" + text.removeprefix(under).strip()
        if re.fullmatch(r"[≤≥]?\d+(?:\s*[-–]\s*\d+)?", text):
            value = normalize_price({"price_range": text}, market, "dinner", source)
            if value.high or value.low:
                return value.kind, value.low, value.high
    mark = MARKS.get(currency)
    if mark:
        text = re.sub(r"^([≤≥]?)" + re.escape(mark) + r"(?=\s*\d)", r"\g<1>" + currency, text)
    if source == "google_maps":
        compact = re.fullmatch(r"(" + re.escape(currency) + r"|₫|Rp)\s*(\d{1,3})[–-](\d{1,3})K", text)
        if compact and compact[1] in (currency, {"VND": "₫", "IDR": "Rp"}.get(currency)):
            lo, hi = int(compact[2])*1000, int(compact[3])*1000
            if 0 < lo <= hi:
                return "range", lo, hi
    if text != unicodedata.normalize("NFKC", row["label"]).strip():
        value = normalize_price({"price_text": text}, market, "dinner", source)
        if value.high or value.low:
            return value.kind, value.low, value.high
    return original


def status(low, high, budget):
    if high is not None and high <= budget:
        return "within"
    if low is not None and low > budget:
        return "over"
    return "unknown"


def slate(rows, budget, market):
    """Budget-first diagnostic, using the shipped relative quality and diversity functions."""
    items = list(rows.values())
    reputation(items, "", rating_scales())
    args = SimpleNamespace(market=market, meal="dinner", time=None, genre=None, budget=budget)
    prices = sorted(r["low"] for r in items if r["low"] and r["high"])
    def tier(r):
        if r["high"] and r["high"] <= budget:
            return 0
        return 1 if not r["low"] or r["low"] <= 2 * budget else max(2, r["low"] // budget)
    def points(r):
        amount = r["high"] if not tier(r) else r["low"] if (r["low"] or 0) > budget else None
        return _score(r, args, price=amount, ctx={"prices": prices})
    return diversify(items, lambda r: r, points, tier, 5)[:5]


def pool(data, stages, normalized=True):
    result = {}
    for batch in data["batches"]:
        if batch["extra"] and batch["extra"] not in stages:
            continue
        for row in batch["rows"]:
            source = batch["source"]
            key = row["key"]
            if key in result and (batch["extra"] not in ("detail", "widen_detail", "control")
                                  or result[key]["provider"] != source):
                continue
            lo, hi = row["low"], row["high"]
            if normalized:
                _, lo, hi = local_bounds(data["market"], source, row)
            result[key] = dict(row, provider=source, low=lo, high=hi, name=f"Venue {key}",
                               area_genre=f"Area / Category {row['category']}")
    return result


def metrics(rows, budget, market):
    top = slate(rows, budget, market)
    return dict(fits=sum(status(r["low"], r["high"], budget) == "within" for r in rows.values()),
                top_fits=sum(status(r["low"], r["high"], budget) == "within" for r in top),
                unknown=sum(status(r["low"], r["high"], budget) == "unknown" for r in top),
                rated=sum(bool(r.get("rating")) for r in top),
                reviewed=sum((r.get("reviews") or 0) >= 20 for r in top),
                sources=len({r["provider"] for r in top}),
                quality=round(sum(r["reputation"]["quality"] for r in top)/len(top), 4) if top else None,
                keys=[r["key"] for r in top])


def compare(data):
    budget = data.get("ceiling")
    if not budget or budget <= 0:
        return
    phases = {b["extra"]: b for b in data["batches"] if b["extra"]}
    initial = pool(data, {"detail"})
    base = metrics(initial, budget, data["market"])
    raw = metrics(pool(data, {"detail"}, False), budget, data["market"])
    for mode, stages in (("listing", ["widen"]), ("listing_detail", ["widen", "widen_detail"]),
                         ("page2", ["next"]), ("control", ["control"])):
        trigger = base["fits"] < 5 and stages[0] in phases
        used = [s for s in stages if trigger and s in phases]
        expanded = pool(data, {"detail", *used})
        result = metrics(expanded, budget, data["market"])
        yield dict(market=data["market"], currency=data["currency"], budget=budget, mode=mode,
                   initial=len(initial), fits_raw=raw["fits"], fits=base["fits"], triggered=int(trigger),
                   extra_rows=len(expanded)-len(initial), added=result["fits"]-base["fits"],
                   new_top=len(set(result["keys"])-set(base["keys"])),
                   first_changed=int(result["keys"][:1]!=base["keys"][:1]),
                   failed=sum(phases[s]["status"] not in ("ok","empty") for s in used),
                   calls=len(used), http=sum(data["costs"][s] for s in used),
                   base_ms=data["base_ms"] + phases.get("detail", {}).get("ms", 0),
                   extra_ms=sum(phases[s]["ms"] for s in used),
                   **{f"{k}_{label}": v for label, summary in (("before",base),("after",result))
                      for k,v in summary.items() if k not in ("keys", "fits")})


def save(path, rows):
    rows = list(rows)
    if rows:
        with path.open("w", newline="", encoding="utf-8-sig") as out:
            writer = csv.DictWriter(out, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def report(root):
    data = {p.stem: json.loads(p.read_text()) for p in sorted(root.glob("??.json"))}
    inventory, tiers, bands = [], Counter(), Counter()
    for m, (_, currency) in MARKET_DIRECTORY.items():
        record = data.get(m, {})
        batches = {b["source"]: b for b in record.get("batches", []) if not b["extra"]}
        for src, profile in PLATFORMS.items():
            direct = src in route(m, "discover").direct
            b = batches.get(src, {})
            rows = b.get("rows", [])
            counts = Counter(local_bounds(m, src, r)[0] for r in rows)
            inventory.append(dict(market=m, currency=currency, provider=src, model=profile.price_model or "local",
                                  direct=int(direct), state=b.get("status", "not_sampled" if direct else "not_routed"),
                                  listings=len(rows), ordinal=counts["ordinal"],
                                  numeric=sum(counts[k] for k in ("amount","range","upper","lower")),
                                  missing=counts["missing"], unverified_currency=counts["unverified_currency"]))
        for b in record.get("batches", []):
            for row in b["rows"]:
                if row["label"]:
                    kind, lo, hi = local_bounds(m,b["source"],row)
                    tiers[m,currency,b["source"],b["extra"] or "listing",row["label"],row["kind"],kind,lo,hi] += 1
        for level, mark, label, n in record.get("bands", []):
            bands[m,level,mark,label] += n
    if (root/"bands.jsonl").exists():
        for line in (root/"bands.jsonl").read_text().splitlines():
            m, groups = json.loads(line)
            if data.get(m, {}).get("bands"):
                continue
            for b,n in groups:
                bands[m,b.get("priceBandId"),b.get("currencySymbol"),b.get("name")] += n
    save(root/"coverage.csv", inventory)
    save(root/"prices.csv", (dict(market=m,currency=c,provider=p,stage=s,label=t,original=o,kind=k,low=l,high=h,n=n)
         for (m,c,p,s,t,o,k,l,h),n in tiers.items()))
    save(root/"comparison.csv", (r for d in data.values() for r in compare(d)))
    save(root/"opentable.csv", (band_record(*k,n) for k,n in sorted(bands.items(),key=str)))


def band_record(market, level, symbol, label, count):
    currency = MARKET_DIRECTORY[market][1]
    label = label or ""
    lo, hi = price_bounds(label)
    if label.startswith(">") and lo == hi:
        hi = None
    expected = {"USD": "$", "JPY": "¥", "GBP": "£", "EUR": "€", "TWD": "NT$",
                "SGD": "S$", "HKD": "HK$", "MYR": "RM", "VND": "₫", "IDR": "Rp",
                "DKK": "kr.", "CRC": "₡", "CZK": "Kč", "HUF": "Ft", "GTQ": "Q", "INR": "₹",
                "FJD": "FJ$", "NZD": "NZ$", "PLN": "zł", "NOK": "kr", "SEK": "kr",
                "PEN": "S/", "TRY": "₺", "ZAR": "R", "ILS": "₪"}
    valid = (symbol == currency or symbol and symbol == expected.get(currency)
             or symbol in ("?", "$") and (currency in label or currency == "CAD" and "CAN$" in label))
    if not valid or lo == hi:
        lo = hi = None
    return dict(market=market, currency=currency, level=level, symbol=symbol, label=label, low=lo, high=hi, n=count)


if __name__ == "__main__":
    report(Path(sys.argv[1]))
