"""The shared connection pool: which connection a request gets, and when it opens its own."""
import socket
import ssl
import threading
import time
from unittest import TestCase, main
from unittest.mock import patch

from tabetai.providers.transport import connections


class Connection:
    sock, closed = None, False

    def close(self):
        self.closed = True


class PoolTest(TestCase):
    def setUp(self):
        self.pool, self.gate = connections.Pool(), threading.Event()
        self.addCleanup(self.gate.set)

    def slowly(self, connection):
        def connect():
            self.gate.wait(5)
            return connection
        return connect

    def test_an_open_connection_comes_before_one_being_opened(self):
        ready = Connection()
        self.pool.open_soon("host", self.slowly(Connection()))
        self.pool.give("host", ready)
        self.assertIs(self.pool.take("host"), ready)

    def test_a_stuck_handshake_does_not_hold_the_request_and_is_kept_for_later(self):
        late = Connection()
        self.pool.open_soon("host", self.slowly(late))
        with patch.object(connections, "WAIT_S", 0.02):
            self.assertIsNone(self.pool.take("host"))
        self.gate.set()
        self.assertIs(self.pool.take("host"), late)

    def test_requests_together_each_get_their_own_connection(self):
        made = [Connection() for _ in range(3)]
        for connection in made:
            self.pool.open_soon("host", self.slowly(connection))
        got = []
        takers = [threading.Thread(target=lambda: got.append(self.pool.take("host"))) for _ in made]
        for taker in takers:
            taker.start()
        time.sleep(0.02)
        self.gate.set()
        for taker in takers:
            taker.join(3)
        self.assertEqual({id(x) for x in got}, {id(x) for x in made})

    def test_a_failed_handshake_leaves_the_request_to_open_its_own(self):
        def refuse():
            raise OSError("refused")
        self.pool.open_soon("host", refuse)
        self.assertIsNone(self.pool.take("host"))
        self.assertIsNone(self.pool.take("other"))

    def test_session_tickets_do_not_look_like_a_closed_connection(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)

        class Tls:  # readable, yet only tickets have come
            fileno, gettimeout, settimeout = ours.fileno, ours.gettimeout, ours.settimeout

            def recv(self, size):
                raise ssl.SSLWantReadError()

        warmed = Connection()
        warmed.sock = Tls()
        ours.settimeout(7)
        theirs.sendall(b"ticket")
        self.assertFalse(connections.hung_up(warmed))
        self.assertEqual(ours.gettimeout(), 7)
        warmed.sock = ours
        self.assertTrue(connections.hung_up(warmed))

    def test_closing_closes_what_is_open(self):
        ready = Connection()
        self.pool.give("host", ready)
        self.pool.close()
        self.assertTrue(ready.closed)
        self.assertIsNone(self.pool.take("host"))

    def test_the_certificates_are_read_once(self):
        self.assertIs(connections.context(), connections.context())


if __name__ == "__main__":
    main()
