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
            newest[kind] = {"kind": kind, "year": edition, "level": level, "label": label.format(year=edition)}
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
        if not kept or honour["year"] > kept["year"]:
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
