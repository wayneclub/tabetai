"""Scheduling hints for one named-food read. These are never menu evidence."""
from .context_evidence import menu_matches
from tabetai.knowledge.db_schema import normalize


def aliases(names):
    return {normalize(t): "requested" for t in names[:64] if isinstance(t, str) and 1 < len(t) <= 180}


def listing_hint(term, ordinal, names):
    """Bind the native result position and a structured dish-name signal to its query."""
    if not isinstance(term, str) or not (0 < len(term) <= 180):
        return {}
    wanted = aliases((term,))
    return {"query": normalize(term), "position": ordinal,
            "dish": any(menu_matches(v, wanted) for v in names[:48])}


def priority(row, names):
    wanted = aliases(names)
    listed = row.get("_named_listing") or {}
    same_query = listed.get("query") in wanted
    pos = listed.get("position") if same_query else None
    pos = pos if type(pos) is int and pos >= 0 else 2**31
    if same_query and listed.get("dish") is True:
        return 0, pos, "listed_dish_hint"
    if menu_matches(row.get("name"), wanted):
        return 1, pos, "branch_name_hint"
    if any(menu_matches(v, wanted) for v in (row.get("categories") or ())[:32]):
        return 2, pos, "category_hint"
    return (4, pos, "native_query_order") if same_query else (5, pos, "no_query_signal")
