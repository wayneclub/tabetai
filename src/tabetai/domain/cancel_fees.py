"""Read the fee of each day from a platform's cancellation text."""

import re

_STEP = re.compile(r"(?:(\d+)日前|(前日)|(当日)|(連絡なし|無断)|(予約時以降))[^\d%％円/]{0,6}(\d{1,2}:\d{2})?[^\d%％円/]{0,8}?([\d,]+)\s*([%％円])[^\d/]{0,4}")


def cancel_steps(text):
    """([(when, days, clock, fee)], whole): `when` is booked, before, day or no_show, and `whole` is False when some
    of the text is not such a step, so the card cannot pass for the full terms."""
    steps, whole = [], True
    for part in filter(None, (p.strip() for p in re.split(r"[/\n、。]", text or ""))):
        found = _STEP.fullmatch(part)
        if not found:
            whole = False
            continue
        days, eve, today, _, booked, clock, amount, unit = found.groups()
        when = "before" if days or eve else "day" if today else "booked" if booked else "no_show"
        steps.append((when, int(days or 1) if when == "before" else 0, clock, f"{amount}%" if unit != "円" else f"¥{int(amount.replace(',', '')):,}"))
    return steps, whole
