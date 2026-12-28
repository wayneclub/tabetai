"""Why a platform lists no seats at a time, judged by the days around it. Pure code."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from itertools import islice
from zoneinfo import ZoneInfo

AFTER = (1, 2, 4, 6)  # cover a weekly closing of two days and a full weekend
BEFORE = (-1, -3)
SOON = (10, 17)       # from today, past a New Year or Golden Week closing
NEAR_MIN = 120


def today_in_japan():
    return datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()


def shifted(day, days):
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def near_time(times, time):
    """The times of the same meal. Without a time, all of them."""
    def clock(text):
        return int(text[:2]) * 60 + int(text[3:5])
    return [t for t in times if not time or abs(clock(t) - clock(time)) <= NEAR_MIN]


def unlisted_reason(day, has_seats, *, today=None, selling=False, each=map):
    """sold_out, not_open_yet, no_seats_around or None (unclear) for a day without seats. `has_seats(day)` reads another day.

    `selling` is given when the shop is known to sell seats now. Otherwise a day soon after `today` must show
    it, because a shop without any seat may be full, closed or not sold here at all. `each` reads several days:
    `map` stops at the first proof, and the `map` of a thread pool suits a site that answers several at a time."""
    if any(each(has_seats, [shifted(day, offset) for offset in AFTER])):
        return "sold_out"
    before = [shifted(day, offset) for offset in BEFORE]
    soon = [near for near in (shifted(today, offset) for offset in SOON) if near < min(before)] if today and not selling else []
    seats = iter(each(has_seats, before + soon))
    if any(islice(seats, len(before))):
        return None  # the sale may end here, or this day may be full
    return "not_open_yet" if selling or any(seats) else "no_seats_around"


def may_not_be_on_sale(day, today):
    """A far day without a seat may be full or not on sale. A nearer one is on sale at any shop that sells."""
    return day > shifted(today, max(SOON))


@contextmanager
def days_reader(day, today):
    """How to read several days. A far day usually needs them all, so they go two at a time. A nearer day is often
    settled by the first, so they go one by one."""
    if may_not_be_on_sale(day, today):
        with ThreadPoolExecutor(2) as pool:
            yield pool.map
    else:
        yield map


def seat_at(day, time, times_on, *, today, each=map):
    """`open`, or the reason that the shop lists no seat for this meal. `times_on(day)` lists a day's times."""
    times = near_time(times_on(day), time)
    if times:
        return "open" if not time or time in times else None
    return unlisted_reason(day, lambda near: bool(near_time(times_on(near), time)), today=today, each=each)
