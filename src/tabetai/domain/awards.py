"""What an award says about a restaurant, whichever platform reports it.

A platform's parser passes what it read to `latest`. An empty list means the platform publishes
awards and shows none. None means it does not say, which is not a point against the place."""

LASTS = 2  # years after which an edition no longer describes the restaurant

# (kind, name): (level, label). Levels line up medals and stars. A selection is wide, so it is lowest.
_KNOWN = {
    ("tabelog_award", "gold"): (4, "Tabelog Award {year} Gold"),
    ("tabelog_award", "silver"): (3, "Tabelog Award {year} Silver"),
    ("tabelog_award", "bronze"): (2, "Tabelog Award {year} Bronze"),
    ("hyakumeiten", None): (1, "Tabelog 百名店 {year}"),
    ("michelin", "three_stars"): (4, "Michelin ★★★ {year}"),
    ("michelin", "two_stars"): (3, "Michelin ★★ {year}"),
    ("michelin", "one_star"): (2, "Michelin ★ {year}"),
    ("michelin", "bib_gourmand"): (1, "Michelin Bib Gourmand {year}"),
    ("michelin", "selected"): (1, "Michelin Selected {year}"),
}
_POINTS = (0.3, 0.7, 0.8, 0.9, 1.0)  # by level, for the ranking
# The usual `quality` of rated places with the award, in ten recorded Tabelog lists of 240 rows.
_STANDS_FOR = (None, 0.5, 0.65, 0.85, 0.86)


def latest(found, year=None):
    """Keep the newest edition of each kind, best first. `found` has (kind, name, year).

    With `year`, editions older than `LASTS` are dropped, so a lost star is not still counted."""
    newest = {}
    for kind, name, edition in found:
        if (kind, name) not in _KNOWN or not isinstance(edition, int):
            continue
        if year and edition < year - LASTS:
            continue
        level, label = _KNOWN[kind, name]
        kept = newest.get(kind)
        if not kept or (edition, level) > (kept["year"], kept["level"]):
            newest[kind] = {"kind": kind, "name": name, "year": edition, "level": level, "label": label.format(year=edition)}
    return _ordered(newest.values())


def _ordered(honours):
    return sorted(honours, key=lambda h: (-h["level"], h["kind"]))


def held(row, info=None):
    """The awards of a place from its page, else its list row. None when neither says."""
    found = (info or {}).get("honours")
    return found if found is not None else (row or {}).get("honours")


def joined(*groups):
    """One restaurant's awards from several platforms, each kind once. None when none of them says."""
    said = [group for group in groups if group is not None]
    newest = {}
    for honour in (h for group in said for h in group):
        kept = newest.get(honour["kind"])
        if not kept or (honour["year"] or 0) > (kept["year"] or 0):
            newest[honour["kind"]] = honour
    return _ordered(newest.values()) if said else None


def labels(honours):
    return [h["label"] for h in honours or ()]


def points(honours):
    """0-1 for the ranking. The best award counts, since several often repeat one judgement."""
    return 0.5 if honours is None else _POINTS[max((h["level"] for h in honours), default=0)]


def implied_quality(honours):
    """The quality an award implies when a place has no rating, or None."""
    return _STANDS_FOR[max((h["level"] for h in honours or ()), default=0)]


# A competition title the place itself holds (a champion cocktail, a
# world-champion bartender, a grand-prix dish) is an honour too, even
# though no platform badges it. It is read from the shop's own page and
# reviews, so the patterns require a competition context, not a bare
# mention of winning.
import re as _re

# Praise is not a title: "世界一美味しい", or "日本" some words before "一つ". So a title needs the
# contest beside the win, or a word that only a winner carries. A gold medal alone is often the sake's.
_CONTEST = r"(?:大賽|大赛|大会|大會|比賽|比赛|競賽|竞赛|コンテスト|コンクール|コンペティション|選手権|カップ|グランプリ|competition|championships?|contest)"
_WIN = r"(?:優勝|优胜|冠軍|冠军|奪冠|夺冠|チャンピオン|グランプリ|最優秀|金賞|金獎|winner|won)"
_CRAFT = r"(?:調酒|调酒|カクテル|バーテンダー|シェフ|料理人|cocktail|bartender|chef)"
_TITLE = r"(?:總冠軍|总冠军|冠軍|冠军|チャンピオン|王者)"
_CHAMPION = tuple((label, _re.compile(pattern, _re.I)) for label, pattern in (
    ("世界冠軍", rf"世界[^。]{{0,14}}{_CONTEST}[^。]{{0,14}}{_WIN}|世界{_CRAFT}?師?{_TITLE}|world champion"),
    ("全國冠軍", rf"(?:全國|全国|日本)[^。]{{0,14}}{_CONTEST}[^。]{{0,14}}{_WIN}|(?:全國|全国|日本){_CRAFT}?師?{_TITLE}|national champion"),
    ("大賽冠軍", rf"総合優勝|總冠軍|championship winner|{_CONTEST}[^。]{{0,8}}{_WIN}|{_CRAFT}[^。]{{0,16}}(?:優勝|冠軍|冠军|奪冠|グランプリ)"),
))


def champion(text):
    """The competition honour named in `text`, or None."""
    if not text:
        return None
    for label, pattern in _CHAMPION:
        if pattern.search(text):
            scope = {"世界冠軍": "world", "全國冠軍": "national"}.get(label, "competition")
            return {"kind": "champion", "name": scope, "year": None, "level": 3, "label": label}
    return None


def with_champion(honours, text):
    """`honours` plus a competition title found in `text`, if any."""
    found = champion(text)
    if not found:
        return honours
    rest = [h for h in honours or () if h["kind"] != "champion"]
    return _ordered(rest + [found])


_BEST_BARS = _re.compile(
    r"(Asia'?s|World'?s|アジア|世界|亞洲|亚洲)[^。]{0,14}(?:50\s*Best\s*Bars?|ベストバー\s*50|50\s*ベストバー)"
    r"(?:[^。#]{0,20}?(?:#|第|No\.?\s*)\s*(\d{1,2})\s*(?:名|位)?)?"
    r"|50\s*Best\s*Bars?[^。]{0,16}(Asia|World|アジア|亞洲)"
    r"(?:[^。#]{0,16}?(?:#|第|No\.?\s*)\s*(\d{1,2})\s*(?:名|位)?)?",
    _re.I)


def best_bars(text):
    """A World's / Asia's 50 Best Bars ranking named in `text`, or None."""
    if not text:
        return None
    m = _BEST_BARS.search(text)
    if not m:
        return None
    scope_word = (m.group(1) or m.group(3) or "").lower()
    scope = "asia" if scope_word.startswith(("asia", "アジア", "亞", "亚")) else "world"
    rank = m.group(2) or m.group(4)
    label = ("Asia's 50 Best Bars" if scope == "asia" else "World's 50 Best Bars")
    if rank:
        label += f" #{rank}"
    return {"kind": "best_bars", "name": scope, "rank": int(rank) if rank else None,
            "year": None, "level": 4 if scope == "world" else 3, "label": label}


def with_text_honours(honours, text):
    """`honours` plus competition / 50 Best titles found in `text`."""
    out = with_champion(honours, text)
    found = best_bars(text)
    if found:
        rest = [h for h in out or () if h["kind"] != "best_bars"]
        out = _ordered(rest + [found])
    return out
