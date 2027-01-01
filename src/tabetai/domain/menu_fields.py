"""Shared source menu record primitives, independent of provider transport."""
import re
import json

def source_row_key(row):
    """Exact bounded source-row equality; retain different wording and variants."""
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _is(node, *kinds):
    """Schema.org allows one type or a list of types."""
    types = node.get("@type")
    return any(kind in kinds for kind in (types if isinstance(types, list) else [types]))


def _words(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def _price_fields(value, currency=None):
    """Keep the source's amount or display label; do not fill an absent currency."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return {}
    text = _words(str(value))
    if not text or len(text) > 150:
        return {}
    code = currency.upper() if isinstance(currency, str) and re.fullmatch(r"[A-Za-z]{3}", currency) else None
    from tabetai.domain.market_directory import MARKET_DIRECTORY
    known = {entry[1] for entry in MARKET_DIRECTORY.values()}
    explicit = [part for part in re.findall(r"(?<![A-Z])[A-Z]{3}(?![A-Z])", text) if part in known]
    if not code and len(set(explicit)) == 1:
        code = explicit[0]
    if not code:
        if "€" in text:
            code = "EUR"
        elif "£" in text:
            code = "GBP"
    result = {"price_original": text, "price_text": f"{text} {code}" if currency and code and code not in text else text}
    if code:
        result["currency"] = code
    else:
        result["price_currency_status"] = "symbol_only" if any(c in text for c in "$¥₩") else "not_stated"
    return result


def _source_notes(item):
    notes = []
    for key in ("suitableForDiet", "allergen", "disclaimer"):
        raw = item.get(key)
        for value in raw if isinstance(raw, list) else [raw]:
            if isinstance(value, dict):
                value = value.get("name") or value.get("@id")
            if isinstance(value, str) and (text := _words(value)) and len(text) <= 300:
                # Schema diet names are source annotations, never an independent dietary guarantee.
                if key == "suitableForDiet" and text.startswith(("https://schema.org/", "http://schema.org/")):
                    text = text.rsplit("/", 1)[-1]
                notes.append(text)
    return list(dict.fromkeys(notes))
