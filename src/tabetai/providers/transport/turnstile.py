"""Let waiting requests start one at a time, the most useful first."""
import heapq
import threading
from contextlib import contextmanager
from itertools import count


class Unneeded(OSError):
    """The page is no longer wanted, and no request was sent for it."""


class Turnstile:
    def __init__(self):
        self._ready = threading.Condition()
        self._waiting, self._order, self._busy = [], count(), False
        self._unneeded = set()

    def forget(self, urls):
        """Turn away the requests for these pages that have not started."""
        with self._ready:
            self._unneeded.update(urls)
            self._ready.notify_all()

    def want(self, url):
        """A new read of a forgotten page counts again."""
        with self._ready:
            self._unneeded.discard(url)

    @contextmanager
    def turn(self, url, rank=0):
        """Hold the turn of one request. Equal ranks go in order of arrival."""
        ticket = rank, next(self._order)
        with self._ready:
            heapq.heappush(self._waiting, ticket)
            try:
                self._ready.wait_for(
                    lambda: url in self._unneeded or not self._busy and self._waiting[0] == ticket)
                if url in self._unneeded:
                    raise Unneeded("The page is no longer needed")
                self._busy = True
            finally:
                self._waiting.remove(ticket)
                heapq.heapify(self._waiting)
                self._ready.notify_all()
        try:
            yield
        finally:
            with self._ready:
                self._busy = False
                self._ready.notify_all()
