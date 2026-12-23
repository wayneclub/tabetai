"""The options shown under a batch of cards."""
from tabetai.localization.i18n import _t


def rating_label(row, provider_names=None):
    """The rating, naming the platform unless it is the main one. Scales differ."""
    if row.get("rating"):
        return f"★ {row['rating']}"
    if not row.get("source_rating"):
        return ""
    name = row.get("provider") or ""
    return f"{(provider_names or {}).get(name, name)} ★ {row['source_rating']}"


def pick_options(args, rows, more=0, provider_names=None):
    """Labels in order. `more` counts the prepared places that follow these."""
    labels = [f"{r['name']} {rating_label(r, provider_names).replace('★ ', '★')}".strip() for r in rows]
    if len(rows) > 1:
        labels += [_t(args, "opt_compare"), _t(args, "pick_for_me")]
    if rows and more:
        first, last = rows[-1]["rank"] + 1, rows[-1]["rank"] + more
        labels.append(_t(args, "opt_more", n=first if first == last else f"{first}–{last}"))
    return labels + [_t(args, "opt_again")]
