"""Disjoint final display groups; never equate different branches by name."""
from tabetai.domain.public_specialty_link import restaurant_id, restaurant_url


def _key(url):
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    # The listing URL includes a translated/optional slug; native specialty
    # records use the immutable restaurant ID without a slug.
    if ident := restaurant_id(url):
        return ("url", restaurant_url(ident))
    return ("url", url.rstrip("/"))


def separate_delivered(summary):
    """Verified rows and their linked branches take precedence over all leads."""
    seen = set()
    for group in ("restaurants", "more_restaurants"):
        for row in summary[group]:
            for rec in (row, *(row.get("also_on") or [])):
                if isinstance(rec, dict) and (key := _key(rec.get("url"))):
                    seen.add(key)
    for group in ("named_food_advisories", "context_alternatives"):
        if group not in summary:
            continue
        selected = []
        for row in summary[group]:
            key = _key(row.get("url"))
            if key and row.get("name") and key not in seen:
                selected.append(row)
                seen.add(key)
                if len(selected) == 3:
                    break
        summary[group] = selected
