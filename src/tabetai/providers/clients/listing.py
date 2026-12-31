"""Parts of a public restaurant listing that several platforms write the same way."""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any
import unicodedata
from urllib.parse import urlsplit

from tabetai.domain.market_places import DISTRICTS, PLACES

_NOT_DIGIT_RE = re.compile(r"[^\d]")


def folded(text: Any) -> str:
    """Text to look for a name in, whichever way a site writes it: "Roberto's Café & Bar" gives "robertos cafe and bar"."""
    plain = "".join(ch for ch in unicodedata.normalize("NFD", str(text or "").casefold()) if not 0x300 <= ord(ch) <= 0x36F)
    plain = unicodedata.normalize("NFC", re.sub(r"['’]", "", plain)).replace("&", " and ").replace("ı", "i")
    return " ".join(re.findall(r"\w+", plain)) or str(text or "").strip().casefold()


def place_id(
    value: Any,
    *,
    bare: Callable[[str], Any],
    path: Callable[[str], re.Match | None],
    owns: Callable[[str], bool],
) -> str | None:
    """Return a place id from a bare id, a path, or a URL of this platform. A URL with a user name is refused.

    `bare` accepts an id on its own, `path` finds one in a path as its first group, `owns` knows the hosts.
    """
    if not isinstance(value, str) or not (text := value.strip()):
        return None
    if bare(text):
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme in ("https", "http"):
        if parts.username or parts.password or not owns((parts.hostname or "").lower()):
            return None
        match = path(parts.path)
    else:
        match = path(text if text.startswith("/") else f"/{text}")
    return match.group(1) if match else None


def rating(value: Any) -> float | None:
    """A positive score from a number or text. Zero means unrated."""
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            number = float(value.replace(",", ""))
        except ValueError:
            return None
        return number if number > 0 else None
    return None


def count(value: Any) -> int | None:
    """A review count from a number or text such as "1,234"."""
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    digits = _NOT_DIGIT_RE.sub("", value) if isinstance(value, str) else ""
    return int(digits) if digits else None


def passes_rating(row: dict[str, Any], minimum: float | None) -> bool:
    """Whether a row meets the asked rating. An unrated place does not."""
    return minimum is None or isinstance(row.get("rating"), (int, float)) and row["rating"] >= minimum


def point(lat: Any, lng: Any) -> dict[str, float] | None:
    """Coordinates written as numbers or text."""
    try:
        return {"lat": float(lat), "lng": float(lng)}
    except (TypeError, ValueError):
        return None


def alias(name: str | None, table: dict[str, str]) -> str:
    """The platform's own word for a cuisine, or the typed word."""
    text = (name or "").strip()
    return table.get(text.casefold(), table.get(text, text))


def with_alias(text: str | None, table: dict[str, str]) -> list[str]:
    """The typed words, then the platform's own word when it differs."""
    raw = (text or "").strip()
    own = alias(raw, table)
    return [raw, own] if own and own.casefold() != raw.casefold() else [raw] if raw else []


def contains(text: str, token: str) -> bool:
    """Whether a text names a token. A Latin word must stand alone."""
    if token.isascii():
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(token.casefold())}(?![a-z0-9])", text.casefold()))
    return token in text


def in_city(market: str, city: str, area: str | None) -> bool:
    """Whether an area names this city or one of its known districts. No area, or the country alone, means its main city."""
    text = (area or "").strip()
    country = PLACES[market].get("thailand", ()) if market == "TH" else ()
    return not text or text.casefold() in {name.casefold() for name in country} or any(
        contains(text, name) for name in (*PLACES[market][city], *DISTRICTS.get((market, city), ())))


def photo(value: Any, owns: Callable[[str], bool]) -> str | None:
    """An HTTPS image URL on one of the platform's image hosts. A URL with a user name is refused."""
    if not isinstance(value, str) or not (value := value.strip()):
        return None
    if value.startswith("//"):
        value = "https:" + value
    if value.startswith("http://"):
        value = "https://" + value[len("http://"):]
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    trusted = parts.scheme == "https" and not parts.username and not parts.password and owns(parts.hostname or "")
    return value if trusted else None


def area_genre(area: str | None, categories: list[str]) -> str | None:
    """"Causeway Bay / Chiu Chow, Hot Pot". Every kind counts: a hot pot place may name its region first."""
    return " / ".join(part for part in (area, ", ".join(categories)) if part) or None
