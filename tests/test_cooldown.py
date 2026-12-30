"""After a 429 the host knows what to say, how long to wait, and when to stop."""
from email.message import Message
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.providers.transport.errors import status_error
from tabetai.application.host.host_exchange import RunFailed, await_file
from tabetai.providers.transport.cooldown import Cooldown, cache_dir, failure
from tabetai.providers.transport import host_turn
from tabetai.providers.transport.http import PublicHTTP


class CooldownTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.now, self.sent = Path(tmp.name), 1000.0, []

    def cooldown(self):
        return Cooldown(directory=self.dir, clock=lambda: self.now)

    def client(self, status=429, retry_after=None):
        sent = self.sent

        class Response:
            will_close = False

            def __init__(self):
                self.status, self.headers = status, Message()
                if retry_after:
                    self.headers["Retry-After"] = retry_after

            def read(self, limit): return b"ok"
            def close(self): pass

        class Connection:
            sock = object()
            def __init__(self, *args, **kwargs): pass
            def request(self, method, path, headers): sent.append(path)
            def getresponse(self): return Response()
            def close(self): pass

        return PublicHTTP(interval=0, factory=Connection, proxy_for=lambda _: None, use_cache=False,
                          cooldown=self.cooldown())

    def fetch(self, client):
        try:
            return client.fetch("https://tabelog.com/tw/", {})
        except HTTPError as error:
            error.close()
            return error

    def test_other_commands_send_nothing_until_the_wait_is_over(self):
        self.fetch(self.client())
        blocked = self.fetch(self.client(200))
        self.assertEqual((blocked.code, len(self.sent)), (429, 1))
        self.now += 61
        self.assertEqual(self.fetch(self.client(200)), "ok")

    def test_server_wait_is_respected(self):
        self.fetch(self.client(retry_after="150"))
        self.assertEqual(self.cooldown().remaining(), 150)

    def test_repeated_limits_wait_longer_and_then_leave_it_to_the_user(self):
        cooldown = self.cooldown()
        cooldown.start()
        first = failure(status_error("u", 429, "limited", None), cooldown)
        self.assertEqual((first["status"], first["retry_after_s"], first["retry"]), (429, 60, "once"))
        self.assertIn("Tell the user now", first["next_step"])
        self.now += 70
        cooldown.start()
        second = failure(status_error("u", 429, "limited", None), cooldown)
        self.assertEqual((second["retry_after_s"], second["retry"]), (300, "user"))
        self.now += 3600
        cooldown.start()
        self.assertEqual(cooldown.remaining(), 60)

    def test_a_provider_that_keeps_limiting_is_left_alone_for_longer(self):
        cooldown, waits = self.cooldown(), []
        for _ in range(6):
            cooldown.start()
            waits.append(cooldown.remaining())
            self.now += waits[-1] + 1
        self.assertEqual(waits, [60, 300, 900, 1800, 3600, 3600])

    def test_the_wait_itself_does_not_make_the_next_limit_look_new(self):
        cooldown = self.cooldown()
        cooldown.start(3600)
        self.now += 3601
        cooldown.start()
        self.assertEqual(cooldown.remaining(), 300)

    def test_requests_limited_together_count_once(self):
        cooldown = self.cooldown()
        cooldown.start()
        self.now += 1
        cooldown.start()
        self.assertEqual((cooldown.repeated, cooldown.remaining()), (False, 59))
        cooldown.start(120)
        self.assertEqual((cooldown.repeated, cooldown.remaining()), (False, 120))

    def test_a_damaged_pause_does_not_hide_a_new_limit(self):
        (self.dir / "cooldown.json").write_text(json.dumps({"until": self.now + 10**9, "at": 0, "count": 1}))
        cooldown = self.cooldown()
        cooldown.start()
        self.assertGreater(cooldown.remaining(), 0)

    def test_an_empty_cache_can_still_share_the_pause(self):
        with TemporaryDirectory() as empty, patch.dict(os.environ, {
                "TABETAI_CACHE_DIR": empty, "TABETAI_PAUSE_DIR": str(self.dir)}):
            Cooldown("naver").start()
            self.assertEqual(host_turn.pace_path("api.place.naver.com").parent, self.dir)
            self.assertEqual(cache_dir(), empty)
        self.assertEqual(Cooldown("naver", directory=self.dir).remaining(), 60)

    def test_the_market_pilot_heeds_a_real_limit_with_its_empty_cache(self):
        with patch.object(sys, "path", [str(ROOT / "tools"), *sys.path]):
            import market_pilot
        with patch.dict(os.environ, {"TABETAI_CACHE_DIR": str(self.dir), "TABETAI_PAUSE_DIR": ""}), \
                patch.object(market_pilot.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)) as run:
            market_pilot.measure("Seoul", pool=True)
        env = run.call_args.kwargs["env"]
        self.assertNotEqual(env["TABETAI_CACHE_DIR"], str(self.dir))
        self.assertEqual(env["TABETAI_PAUSE_DIR"], str(self.dir))

    def test_wrapped_errors_keep_their_status(self):
        try:
            try:
                raise status_error("u", 403, "denied", None)
            except HTTPError as error:
                raise ValueError("stopped") from error
        except ValueError as error:
            payload = failure(error, self.cooldown())
        self.assertEqual((payload["error"], payload["status"], payload["retry"]), ("stopped", 403, "user"))
        self.assertEqual(failure(ValueError("bad date"), self.cooldown()), {"error": "bad date"})

    def test_refused_access_does_not_start_a_timer(self):
        self.fetch(self.client(403))
        self.assertEqual(self.cooldown().remaining(), 0)

    def command(self, *args):
        done = subprocess.run([sys.executable, str(ROOT / "tools/tabetai_cli.py"), *args], capture_output=True,
                              text=True, timeout=20, env=dict(os.environ, TABETAI_CACHE_DIR=str(self.dir)))
        return done.returncode, json.loads(done.stdout)

    def test_wait_command_answers_at_once_when_nothing_is_pending(self):
        self.assertEqual(self.command("wait"), (0, {"ready": True, "retry_after_s": 0}))

    def test_a_limited_search_tells_the_host_what_to_do(self):
        Cooldown(directory=self.dir).start()
        code, payload = self.command("recommend", "--area", "上野", "--genre", "ramen", "--regional-alternatives",
                                     "--muse-assist", str(self.dir / "h"), "--out-dir", str(self.dir / "o"), "--detach")
        self.assertEqual((code, payload["status"], payload["retry"]), (1, 429, "once"))
        self.assertGreater(payload["retry_after_s"], 0)


class DeadRunTest(TestCase):
    def test_a_run_that_died_is_reported_at_once(self):
        with TemporaryDirectory() as tmp:
            gone = subprocess.Popen([sys.executable, "-c", ""])
            gone.wait()
            Path(tmp, "run.pid").write_text(str(gone.pid))
            with self.assertRaises(RunFailed) as error:
                await_file(Path(tmp), "delivery", timeout=5)
            self.assertIn("next_step", error.exception.payload)
