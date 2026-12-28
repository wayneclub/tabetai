"""The options shown under a batch of cards."""
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.ratings import MAIN, ratings


def rating_label(row, provider_names=None):
    """The rating, naming the platform unless it is the main one. Scales differ."""
    shown = ratings(row, provider_names)
    if not shown:
        return ""
    return f"★ {shown[0].value}" if shown[0].platform == MAIN else str(shown[0])


def pick_options(args, rows, more=0, provider_names=None):
    """Labels in order. `more` counts the prepared places that follow these."""
    labels = [f"{r['name']} {rating_label(r, provider_names).replace('★ ', '★')}".strip() for r in rows]
    if len(rows) > 1:
        labels += [_t(args, "opt_compare"), _t(args, "pick_for_me")]
    if rows and more:
        first, last = rows[-1]["rank"] + 1, rows[-1]["rank"] + more
        labels.append(_t(args, "opt_more", n=first if first == last else f"{first}–{last}"))
    return labels + [_t(args, "opt_again")]
