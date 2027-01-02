"""Diagnostic counts only. Never equate a review, a display name and an account."""
from collections import Counter
from datetime import date, timedelta
from unicodedata import normalize


def trailing_counts(dates, day):
    """Count calendar-day posting activity in adjacent 7- and 28-day intervals."""
    ages = [(day-d).days for d in dates]
    return sum(0 <= a < 7 for a in ages), sum(7 <= a < 35 for a in ages)


def audit(items, *, newest=False, today=None):
    """Compare complete trailing windows only on a contiguous newest-first feed."""
    texts, histories, dates, seen = Counter(), {}, [], set()
    complete = True
    authors_by_text = set()
    for item in items:
        if not isinstance(item, dict):
            complete = False
            continue
        author = item.get("author_id")
        key = item.get("review_id") or item.get("id")
        if type(key) not in (str, int) or not key:
            if not isinstance(author, str) or not author:
                complete = False
                continue
            complete = False
            key = ("account", author)
        if key in seen:
            continue
        seen.add(key)
        identity = ("author", author) if isinstance(author, str) and author else ("review", key)
        count = item.get("author_reviews")
        if type(count) is int and count >= 0:
            histories[identity] = max(histories.get(identity, 0), count)
        text = item.get("original_text") or (None if item.get("translated") else item.get("text"))
        if isinstance(text, str):
            clean = ''.join(c for c in normalize("NFKC", text).casefold() if c.isalnum())
            if len(clean) >= 32 and (identity, clean) not in authors_by_text:
                authors_by_text.add((identity, clean))
                texts[clean] += 1
        stamp = item.get("published_at") or item.get("submitted_at")
        if isinstance(stamp, str) and not item.get("published_at_relative"):
            try:
                dates.append(date.fromisoformat(stamp[:10]))
            except ValueError:
                pass
    if not seen:
        return {}
    n = len(histories)
    short = sum(v <= 2 for v in histories.values())
    copies = max(texts.values(), default=0)
    flags = []
    out = dict(records=len(seen), long_texts=sum(texts.values()), largest_group=copies,
               known_history=n, limited_history=short, dated=len(dates))
    if copies >= 3:
        flags.append("repeated_text")
    if n >= 10 and short >= .8*n:
        flags.append("limited_history")
    if (newest and complete and today and len(dates) == len(seen) and dates == sorted(dates, reverse=True)
            and dates[0] <= today and dates[-1] <= today - timedelta(days=35)):
        week, prior = trailing_counts(dates, today)
        out.update(week=week, prior_28=prior)
        if week >= 8 and week >= prior:
            flags.append("burst")
    return dict(out, signals=flags)
