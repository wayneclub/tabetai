"""Confirm a venue across catalogs without mixing offers or replacing source URLs."""

from tabetai.domain.venue import expanded_label, identity_conflict, names, phone_would_prove, related_names, same_place

_NAMES = ("name", "name_ja", "name_en", "name_ko", "name_th", "name_fr", "name_zh", "venue_alias")
TRANSLATED_READS = 2


def confirmed_match(target, rows, catalog, locale, *, identity_limit, missing_geo_only=False):
    """Use list evidence first. Each workflow sets its own detail-read budget."""
    possible, translated = [], []
    # A translated or decorated name neither proves nor disproves a place: only its own page can.
    by_page = getattr(catalog, "list_names_inexact", False) is True
    for row in rows:
        match = same_place(target, row)
        if match is True:
            return row
        if match is False and by_page and not (missing_geo_only and row.get("geo")):
            facts = {k: v for k, v in row.items() if k not in _NAMES}
            if same_place(target, facts) is not False:
                translated.append(row)
            continue
        if match is False or len(possible) >= identity_limit:
            continue
        if missing_geo_only and row.get("geo") and not (target.get("telephone") and phone_would_prove(target, row)):
            continue
        if related_names(row, target):
            possible.append(row)
        elif by_page:
            translated.append(row)
    # Read the pages that share most of the name first.
    wanted = set("".join(names(target)))
    translated.sort(key=lambda row: (not expanded_label(target, row), -len(wanted & set("".join(names(row))))))
    possible += translated[:max(0, min(TRANSLATED_READS, identity_limit - len(possible)))]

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
            if identity_conflict(row, evidence) or (row.get("id") and evidence.get("id")
                                                    and str(row["id"]) != str(evidence["id"])):
                continue
            resolved = {
                **row,
                **{k: v for k, v in evidence.items() if v not in (None, "", [], {})},
                "url": row["url"],
            }
            if same_place(target, resolved) is True:
                return resolved
    return None


def linked_match(target, catalog, url, locale, proven=lambda a, b: same_place(a, b) is True):
    """A directory link is a candidate. Validate the seller's own page before checking seats."""
    expected = catalog.restaurant_id(url)
    if not expected:
        return None
    identity = getattr(catalog, "identity", None)
    row = {"url": url, "id": expected}
    info = identity(row, locale) if callable(identity) else catalog.detail(url, locale)
    if not info or not proven(target, info):
        return None
    if info.get("id") and str(info["id"]) != str(expected):
        return None
    if info.get("url") and catalog.restaurant_id(info["url"]) != expected:
        return None
    return {**info, **row}
