"""The start times of one place by day and party size, for each platform apart.

A card cannot ask again after it was sent. So the days and sizes that a reader may turn to are read before it is made."""

import re
from threading import Condition, Thread
from time import monotonic

from tabetai.domain.seat_days import week_from

WAIT_S = 10  # for the last answers, after every platform told its own seats
DAYS = 14
_AT_ONCE = 4  # reads of one platform side by side
_MOST_FAILED = 3  # single reads that may fail before a platform is left alone
_MOST_CELLS = 36  # reads of a platform that answers one day and size at a time


def sizes_near(people):
    """The party sizes to read, the asked one first and then the nearest: 1 to 8, or two around a larger party."""
    sizes = range(1, 9) if people <= 8 else range(people - 2, people + 3)
    return sorted(sizes, key=lambda size: (abs(size - people), -size))


def told_times(checked):
    """`{"19:00": its discount or None}`, empty when the platform says that this party finds no table, else None."""
    times = {}
    for slot in checked.get("slots") or checked.get("available_times") or ():
        time, percent = (slot.get("time"), slot.get("discount_percent")) if isinstance(slot, dict) else (slot, None)
        if isinstance(time, str) and re.fullmatch(r"\d{2}:\d{2}", time):
            times[time] = percent
    return dict(sorted(times.items())) if times else {} if checked.get("availability_status") == "unavailable" else None


def _refused(error):
    """Whether the site itself said no, also behind a wrapped error."""
    while error is not None:
        if (getattr(error, "code", None) or getattr(error, "status", None)) in (401, 403, 429):
            return True
        error = error.__cause__
    return False


def _cell_reads(catalog, venue, days, sizes, locale):
    """One read for each day and size of the first week: first the asked day, then the asked size, then the rest."""
    def read(day, size):
        return lambda: {(day, size): dict.fromkeys(sorted(catalog.availability_slots(venue, day, size, locale)))}

    week = days[:7]
    cells = sorted(((day, size) for day in week for size in sizes if size in sizes[:6]),
                   key=lambda cell: (min(week.index(cell[0]), sizes.index(cell[1])) > 0, week.index(cell[0]) > 0,
                                     sizes.index(cell[1]), week.index(cell[0])))
    return [read(*cell) for cell in cells[:_MOST_CELLS]], cells[:_MOST_CELLS]


class SeatGrid:
    """Reads the days and sizes around a visit behind the first answer of each platform.

    A catalog with `seat_reads(venue, days, sizes, time)` returns a list of reads that hold many cells each. A read
    returns `{(day, size): {time: discount or None}}`, and an empty value means that the site answered without a time.
    Any other catalog that lists times is asked cell by cell. What no read told stays unknown."""

    def __init__(self):
        self._found, self._open, self._changed = {}, 0, Condition()

    def follow(self, name, catalog, asked, venue, checked):
        """Read on from `checked`, the answer of this platform for the visit in `asked`."""
        known = {}
        if (times := told_times(checked)) is not None:
            known[asked.date, asked.people] = times
        with self._changed:
            self._found[name] = known
        if checked.get("availability_status") == "unsupported" and checked.get("availability_reason") == "no_online_booking":
            return
        many = callable(getattr(catalog, "seat_reads", None))
        if not many and (getattr(catalog, "lists_times", True) is False or not callable(getattr(catalog, "availability_slots", None))):
            return
        with self._changed:
            self._open += 1
        Thread(target=self._start, args=(known, catalog, asked, {**venue, "url": asked.url}, checked, many), daemon=True).start()

    def _start(self, known, catalog, asked, venue, checked, many):
        limits, days = checked.get("booking_limits") or {}, week_from(asked.date, DAYS)
        sizes = [size for size in sizes_near(asked.people) if limits.get("min_people", 1) <= size <= limits.get("max_people", size)]
        states, reads, cells = checked.get("day_states") or {}, [], None
        try:
            days = [day for day in days if states.get(day) not in ("closed", "rest") and day <= limits.get("last_day", day)]
            if days and sizes and many:
                reads = catalog.seat_reads(venue, days, sizes, asked.time)
            elif days and sizes:
                reads, cells = _cell_reads(catalog, venue, days, sizes, asked.locale)
                reads = [read for read, cell in zip(reads, cells) if cell not in known]
        except Exception:
            pass  # the first answer still stands
        with self._changed:
            workers = min(_AT_ONCE, len(reads))
            self._open += workers - 1
            self._changed.notify_all()
        for _ in range(workers):
            Thread(target=self._read, args=(known, reads), daemon=True).start()

    def _read(self, known, reads):
        failed = 0
        try:
            while True:
                with self._changed:
                    if not reads:
                        return
                    read = reads.pop(0)
                try:
                    told = read()
                except Exception as error:  # these cells stay unknown, and a site that refuses is not asked again
                    failed += 1
                    if _refused(error) or failed == _MOST_FAILED:
                        with self._changed:
                            reads.clear()
                    continue
                with self._changed:
                    for cell, times in told.items():
                        known.setdefault(cell, times)
        finally:
            with self._changed:
                self._open -= 1
                self._changed.notify_all()

    def answered(self):
        """The platforms that told something for any day, a table or none."""
        with self._changed:
            return [name for name, known in self._found.items() if known]

    def collect(self, wait=WAIT_S):
        """`{platform: {day: {size: {time: discount or None}}}}` of all that is known when the time is up."""
        end, grid = monotonic() + wait, {}
        with self._changed:
            while self._open and (left := end - monotonic()) > 0:
                self._changed.wait(left)
            for name, known in self._found.items():
                grid[name] = {}
                for (day, size), times in sorted(known.items()):
                    grid[name].setdefault(day, {})[size] = times
        return grid
