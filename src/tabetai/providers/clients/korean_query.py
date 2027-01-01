"""Turn a place and a cuisine in any language into the Korean words Korean platforms search by."""

from __future__ import annotations

from functools import lru_cache
import re

from tabetai.domain.market_food import bundled_query_aliases
from tabetai.domain.market_places import local_names

_TOKEN_RE = re.compile(r"\S+")

# Korean map searches are strongest with Korean place and cuisine words.
_PLACE_ALIASES = local_names("KR")

@lru_cache(maxsize=1)
def _cuisine_aliases():
    return bundled_query_aliases("KR")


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
    return _rewrite(name, _cuisine_aliases())


def search_text(area: str | None, words: str | None = None) -> str:
    """Build the Korean query that map searches answer most reliably."""
    place = place_query(area)
    cuisine = cuisine_query(words) if words else ""
    if place and cuisine:
        return f"{place} {cuisine}"
    if place:
        return f"{place} 맛집"
    return cuisine
