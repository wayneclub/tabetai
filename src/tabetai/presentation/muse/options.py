"""The options shown under a batch of cards."""
from tabetai.localization.i18n import _t


def pick_options(args, rows, more=0):
    """Labels in order. `more` counts the prepared places that follow these."""
    labels = [f"{r['name']} ★{r['rating']}" if r.get("rating") else r["name"] for r in rows]
    if len(rows) > 1:
        labels += [_t(args, "opt_compare"), _t(args, "pick_for_me")]
    if rows and more:
        first, last = rows[-1]["rank"] + 1, rows[-1]["rank"] + more
        labels.append(_t(args, "opt_more", n=first if first == last else f"{first}–{last}"))
    return labels + [_t(args, "opt_again")]
