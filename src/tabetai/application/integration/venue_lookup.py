"""Confirm a venue across catalogs without mixing offers or replacing source URLs."""

from tabetai.domain.venue import same_place, similar_name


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
        if similar_name(row.get("name"), target.get("name")):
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
