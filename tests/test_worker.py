"""Offline tests for the optional worker that keeps `prewarm` and `recommend` warm."""

import io
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest import TestCase, skipUnless
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai import worker
from tabetai.providers.adapters import tablecheck
from tabetai.providers.transport import browser_http, keepalive
from tabetai.providers.transport.http import PublicHTTP, client

SEARCH = ["recommend", "--area", "Ginza"]


class EligibleTest(TestCase):
    def test_off_unless_asked_for_and_when_the_cache_is_refused(self):
        for env in ({}, {"TABETAI_WORKER": "1", "TABETAI_NO_CACHE": "1"}):
            with self.subTest(env), patch.dict(os.environ, env):
                if not env:
                    os.environ.pop("TABETAI_WORKER", None)
                self.assertIsNone(worker.try_run(SEARCH))

    def test_only_public_searches_that_need_no_process_of_their_own(self):
        for argv, fits in (
            (SEARCH, True), (["prewarm", "--area", "Ginza"], True), ([], False), (["recommend", "--help"], False),
            (["search", "--area", "Ginza"], False), (["book"], False), (["login"], False), (["points"], False),
            (["recommend", "--select-stdin"], False), (["recommend", "--sel"], False), (["recommend", "--detach"], False),
        ):
            self.assertEqual(worker.eligible(argv), fits, argv)

    def test_other_settings_folder_or_code_use_another_worker(self):
        with patch.dict(os.environ):
            os.environ.pop("TABETAI_PROBE", None)
            plain = worker.socket_path()
            with patch.object(worker.sys, "executable", "/another/path/of/python3"):
                self.assertEqual(plain, worker.socket_path())
            os.environ["TABETAI_PROBE"] = "1"
            self.assertNotEqual(plain, worker.socket_path())
            del os.environ["TABETAI_PROBE"]
            os.environ["https_proxy"] = "http://proxy.test:1"
            self.assertNotEqual(plain, worker.socket_path())
        with patch.object(worker.os, "getcwd", return_value="/elsewhere"):
            self.assertNotEqual(plain, worker.socket_path())

    def test_the_socket_lives_in_the_runtime_folder_when_there_is_one(self):
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/1"}):
            self.assertEqual(worker.socket_path().parent, Path("/run/user/1/tabetai"))
            del os.environ["XDG_RUNTIME_DIR"]
            self.assertEqual(worker.socket_path().parent, Path.home() / ".cache/tabetai/run")


@skipUnless(hasattr(socket, "AF_UNIX") and worker.fcntl, "needs Unix sockets")
class WorkerTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir="/tmp")  # socket paths have a short limit
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "run" / "w.sock"
        env = patch.dict(os.environ, {"TABETAI_WORKER": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TABETAI_NO_CACHE", None)
        spawn = patch.object(worker, "spawn_worker", return_value=True)
        self.spawn = spawn.start()
        self.addCleanup(spawn.stop)

    def start(self, run_cli, idle_s=0.5, **options):
        thread = threading.Thread(target=worker.serve, args=(self.path,),
                                  kwargs={"idle_s": idle_s, "run_cli": run_cli, **options}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.until(self.listening)
        return thread

    def listening(self):
        with socket.socket(socket.AF_UNIX) as sock:
            return sock.connect_ex(str(self.path)) == 0

    def until(self, ready):
        end = time.monotonic() + 3
        while not ready() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(ready())

    def call(self, argv=SEARCH, out=None):
        out, err = out or io.StringIO(), io.StringIO()
        return worker.try_run(argv, path=self.path, out=out, err=err), out.getvalue(), err.getvalue()

    @staticmethod
    def say(text, name="out"):
        getattr(worker._own, name).write(text)

    def test_the_caller_gets_output_errors_and_exit_code(self):
        def cli(argv):
            self.say(f"{argv}\n")
            self.say("warn\n", "err")
            sys.exit(3)

        self.start(cli)
        self.assertEqual(self.call(), (3, f"{SEARCH}\n", "warn\n"))
        self.assertEqual([oct(p.stat().st_mode & 0o777) for p in (self.path, self.path.parent)], ["0o600", "0o700"])

    def test_output_arrives_while_the_command_still_runs(self):
        first_seen, seen = threading.Event(), []

        class Watch(io.StringIO):
            def write(self, text):
                first_seen.set()
                return super().write(text)

        def cli(argv):
            self.say("stage 1\n")
            seen.append(first_seen.wait(3))

        self.start(cli)
        self.assertEqual(self.call(out=Watch())[0], 0)
        self.assertEqual(seen, [True])

    def test_two_searches_run_at_once_and_each_caller_gets_its_own_output(self):
        both, answers = threading.Barrier(2, timeout=3), {}

        def cli(argv):
            both.wait()
            self.say(argv[-1] + "\n")

        self.start(cli)
        calls = [threading.Thread(target=lambda area=area: answers.update({area: self.call(["recommend", "--area", area])}))
                 for area in ("Ueno", "Ginza")]
        for call in calls:
            call.start()
        for call in calls:
            call.join(5)
        self.assertEqual(answers, {"Ueno": (0, "Ueno\n", ""), "Ginza": (0, "Ginza\n", "")})

    def test_a_started_command_is_never_run_again(self):
        runs = []

        def cli(argv):
            runs.append(1)
            time.sleep(worker.READY_S + 0.2)  # longer than any handover deadline
            worker._own.out._sock.shutdown(socket.SHUT_RDWR)  # as when the worker dies

        self.start(cli)
        code, _, err = self.call()
        self.assertEqual((code, runs), (1, [1]))  # not None, which would run it again
        self.assertIn("stopped", err)

    def test_a_caller_that_gave_up_leaves_no_run_behind(self):
        runs = []
        thread = self.start(lambda argv: runs.append(1))
        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(str(self.path))
            worker._send(sock, {"argv": SEARCH})
        thread.join(5)
        self.assertEqual(runs, [])

    def test_the_worker_itself_refuses_other_commands(self):
        runs = []
        self.start(lambda argv: runs.append(1))
        with patch.object(worker, "eligible", side_effect=[True, False]):
            self.assertIsNone(self.call(["login"])[0])
        self.assertEqual(runs, [])

    def test_a_second_worker_leaves_the_first_ones_socket_alone(self):
        self.start(lambda argv: self.say("first\n"))
        worker.serve(self.path, idle_s=0.1, run_cli=lambda argv: self.say("second\n"))
        self.assertEqual(self.call()[:2], (0, "first\n"))

    def test_a_socket_left_by_a_crash_is_replaced(self):
        self.path.parent.mkdir()
        with socket.socket(socket.AF_UNIX) as dead:
            dead.bind(str(self.path))
        self.assertIsNone(self.call()[0])
        self.spawn.assert_called_once()
        self.start(lambda argv: self.say("new\n"))
        self.assertEqual(self.call()[:2], (0, "new\n"))

    def test_prewarm_waits_for_a_new_worker_so_its_connections_stay(self):
        self.spawn.side_effect = lambda path: self.start(lambda argv: None) is not None
        self.assertEqual(self.call(["prewarm", "--area", "Ginza"])[0], 0)

    def test_an_idle_or_too_large_worker_leaves_and_removes_its_socket(self):
        for options in ({"idle_s": 0.1}, {"idle_s": 60, "most_memory": 1}):
            with self.subTest(options):
                worker.serve(self.path, run_cli=lambda argv: None, **options)
                self.assertFalse(self.path.exists())

    def test_a_refusal_ends_with_its_command_and_pages_stay(self):
        self.addCleanup(client.resume)
        self.addCleanup(browser_http._MEM_CACHE.pop, "https://x.test/", None)
        client._blocked = 403
        browser_http._MEM_CACHE["https://x.test/"] = (time.monotonic() + 900, "page")
        browser_http._HOST_BLOCKED["x.test"] = (403, 0.0)
        seen = []
        self.start(lambda argv: seen.append((client.blocked_status, dict(browser_http._HOST_BLOCKED),
                                             "https://x.test/" in browser_http._MEM_CACHE)))
        self.assertEqual(self.call()[0], 0)
        self.assertEqual(seen, [(None, {}, True)])


class ConnectionTest(TestCase):
    def test_a_connection_the_server_closed_is_not_used_again(self):
        http = PublicHTTP(interval=0, use_cache=False)
        key, made = ("tabelog.com", None), object()
        http._factory = lambda *args, **kwargs: made
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        kept = type("Connection", (), {"sock": ours, "close": ours.close})()
        http._checkin(key, kept, True)
        self.assertIs(http._checkout(key, "tabelog.com", None), kept)
        http._checkin(key, kept, True)
        theirs.close()
        self.assertIs(http._checkout(key, "tabelog.com", None), made)

    def test_a_booking_page_is_never_kept(self):
        with patch.object(browser_http, "fetch_plain", return_value="") as fetch, \
                patch.object(keepalive, "warm_host") as warm:
            tablecheck._default_web_fetch(tablecheck.shop_page_url("shop", "en"))
            warm.assert_not_called()
            tablecheck._default_web_fetch(tablecheck.booking_url("shop", "en", date="2027-01-05", people=2))
            warm.assert_called_once_with("tablecheck", "production-booking.tablecheck.com")  # its seats come next
        self.assertEqual([call.kwargs["cache"] for call in fetch.call_args_list], [True, False])

    def test_two_readers_of_one_page_send_one_request(self):
        url, sent = "https://pair.test/page", []
        self.addCleanup(browser_http._MEM_CACHE.pop, url, None)

        def read(*args):
            sent.append(1)
            time.sleep(0.1)
            return "page"

        with patch.object(browser_http, "_read_plain", side_effect=read):
            got = []
            readers = [threading.Thread(target=lambda: got.append(browser_http.fetch_plain(url))) for _ in range(2)]
            for reader in readers:
                reader.start()
            for reader in readers:
                reader.join(3)
        self.assertEqual((sent, got, browser_http._READING), ([1], ["page", "page"], {}))

    def test_a_pool_keeps_one_live_connection_and_drops_a_closed_one(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        made = []

        def connect(host, timeout, context):
            made.append(host)
            return type("Connection", (), {"sock": ours, "connect": lambda self: None, "close": lambda self: None})()

        pool = keepalive.Pool(connect)
        with patch.object(keepalive.urllib.request, "getproxies", return_value={}):
            pool.warm("x.test")
            pool.warm("x.test")  # already open
        self.assertEqual(made, ["x.test"])
        theirs.close()
        self.assertIsNone(pool.take("x.test"))
