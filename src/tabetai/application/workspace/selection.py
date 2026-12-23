"""Resolve a single user-selected record before removal."""


def _remove_unique(items, index, name, kind):
    """Remove by index, or by name only when it matches exactly one entry.

    Substring removal used to delete every entry containing the text, so
    removing one favorite could silently wipe several same-named branches.
    """
    if index:
        if not 1 <= index <= len(items):
            raise ValueError(f"no {kind} at index {index} (have {len(items)})")
        return [items.pop(index - 1)]
    if name:
        exact = [x for x in items if (x.get("name") or "") == name]
        hits = exact or [x for x in items if name in (x.get("name") or "")]
        if not hits:
            raise ValueError(f"no {kind} matching {name!r}; nothing removed")
        if len(hits) > 1:
            names = ", ".join(repr(x.get("name")) for x in hits)
            raise ValueError(
                f"{name!r} matches {len(hits)} {kind}s ({names}); remove by --index instead; nothing removed"
            )
        items.remove(hits[0])
        return hits
    raise ValueError("remove needs --index or --name")
