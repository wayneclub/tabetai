"""Open HTTPS connections kept for the next request to the same host, and the one TLS context they share."""

from collections import defaultdict, deque
from concurrent.futures import Future
import select
import ssl
import threading
from urllib.request import HTTPRedirectHandler

WAIT_S = 1.0  # a handshake takes about 0.1 s, so one that takes longer is stuck

_context = None
_context_lock = threading.Lock()


class NoRedirect(HTTPRedirectHandler):
    """The caller decides about a redirect: it may lead to a sign-in page or to another host."""

    def redirect_request(self, *args, **kwargs):
        return None


def context():
    """Reading the trusted certificates takes about 8 ms, so it happens once."""
    global _context
    with _context_lock:
        if _context is None:
            _context = ssl.create_default_context()
        return _context


def hung_up(conn):
    """True when the server closed an idle connection.

    A TLS 1.3 server also sends session tickets after the handshake. They wait on a connection that has
    sent nothing yet, and reading shows that no page data and no end came with them."""
    try:
        if not conn.sock or not select.select([conn.sock], [], [], 0)[0]:
            return False
    except (OSError, TypeError, ValueError):  # closed here, or a stand-in without a real socket
        return False
    timeout = conn.sock.gettimeout()
    try:
        conn.sock.settimeout(0)
        conn.sock.recv(1)
        return True  # the end, or bytes that no request asked for
    except (BlockingIOError, ssl.SSLWantReadError):
        conn.sock.settimeout(timeout)
        return False
    except OSError:
        return True


class Pool:
    """Idle connections by key. One still being opened counts, so its request does not open another."""

    def __init__(self):
        self._idle, self._lock = defaultdict(deque), threading.Lock()

    def _next(self, key):
        """An open connection before one that is still being opened."""
        with self._lock:
            waiting = self._idle[key]
            if not waiting:
                return None
            found = next((ready for ready in waiting if ready.done()), waiting[0])
            waiting.remove(found)
            return found

    def take(self, key):
        """A live connection, or None: then the request opens its own and reports any error."""
        while ready := self._next(key):
            try:
                connection = ready.result(WAIT_S)
            except TimeoutError:
                if not ready.done():  # it may still serve a later request
                    with self._lock:
                        self._idle[key].append(ready)
                return None
            except Exception:
                return None
            if not hung_up(connection):
                return connection
            connection.close()
        return None

    def give(self, key, connection):
        ready = Future()
        ready.set_result(connection)
        with self._lock:
            self._idle[key].append(ready)

    def open_soon(self, key, connect):
        """Run `connect` in the background and keep the open connection it returns. This sends no request."""
        ready = Future()
        with self._lock:
            self._idle[key].append(ready)

        def run():
            try:
                ready.set_result(connect())
            except Exception as error:
                ready.set_exception(error)

        threading.Thread(target=run, daemon=True).start()

    def close(self):
        with self._lock:
            idle = [ready for waiting in self._idle.values() for ready in waiting]
            self._idle.clear()
        for ready in idle:
            if ready.done() and not ready.exception():
                ready.result().close()
