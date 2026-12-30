"""One vocabulary for what a platform's calendar says about a day.

`open` has seats, `few` has the last ones, `full` has none, `closed` cannot be booked online that day,
and `rest` is a day the shop itself is closed.
A day the calendar does not list has no state, which is unknown and never full."""

from datetime import date, timedelta

STATES = ("open", "few", "full", "closed", "rest")


def iso_days(marks, meaning):
    """`{YYYYMMDD: a platform's own mark}` as `{YYYY-MM-DD: state}`. A mark without a meaning is left out."""
    return {f"{day[:4]}-{day[4:6]}-{day[6:8]}": meaning[mark] for day, mark in marks.items() if mark in meaning}


def best_of(calendars):
    """The best state of each day over several platforms: one with seats is enough."""
    found = {}
    for calendar in calendars:
        for day, state in calendar.items():
            if day not in found or STATES.index(state) < STATES.index(found[day]):
                found[day] = state
    return found


def week_from(first, count=7):
    start = date.fromisoformat(first)
    return [(start + timedelta(days=offset)).isoformat() for offset in range(count)]
