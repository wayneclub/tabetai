"""Confirm a venue across catalogs without mixing offers or replacing source URLs."""

from tabetai.domain.venue import related_names, same_place


def confirmed_match(target, rows, catalog, locale, *, identity_limit, missing_geo_only=False):
    """Use list evidence first. Each workflow sets its own detail-read budget."""
    possible = []
    for row in rows:
        match = same_place(target, row)
        if match is True:
            return row
        if match is False or len(possible) >= identity_limit:
            continue
        if missing_geo_only and row.get("geo"):
            continue
        if related_names(row, target):
            possible.append(row)

    identity = getattr(catalog, "identity", None)
    if not callable(identity):
        return None
    for row in possible:
        try:
            evidence = identity(row, locale)
        except Exception as error:
            if (getattr(error, "code", None) or getattr(error, "status", None)) in (401, 403, 429):
                raise
            continue
        if evidence:
            resolved = {
                **row,
                **{k: v for k, v in evidence.items() if v not in (None, "", [], {})},
                "url": row["url"],
            }
            if same_place(target, resolved) is True:
                return resolved
    return None


def linked_match(target, catalog, url, locale):
    """A directory link is a candidate. Validate the seller's own page before checking seats."""
    expected = catalog.restaurant_id(url)
    if not expected:
        return None
    identity = getattr(catalog, "identity", None)
    row = {"url": url, "id": expected}
    info = identity(row, locale) if callable(identity) else catalog.detail(url, locale)
    if not info or same_place(target, info) is not True:
        return None
    if info.get("id") and str(info["id"]) != str(expected):
        return None
    if info.get("url") and catalog.restaurant_id(info["url"]) != expected:
        return None
    return {**info, **row}
