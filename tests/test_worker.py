"""Offline tests for the optional fail-open Unix domain socket worker."""

import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai import worker


class WorkerTest(TestCase):
    def test_disabled_by_default_and_only_read_commands_eligible(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TABETAI_WORKER", None)
            self.assertFalse(worker.enabled())
            self.assertIsNone(worker.try_run(["search", "--area", "Ginza"]))
        self.assertTrue(worker.eligible(["recommend", "--area", "Ginza"]))
        self.assertTrue(worker.eligible(["detail", "--url", "https://example.com"]))
        self.assertFalse(worker.eligible(["recommend", "--help"]))
        self.assertFalse(worker.eligible(["book", "--url", "https://example.com"]))
        self.assertFalse(worker.eligible([]))

    def test_serve_runs_command_isolates_state_and_retires_on_stale_version(self):
        if not hasattr(__import__("socket"), "AF_UNIX"):
            self.skipTest("AF_UNIX not supported")
        with TemporaryDirectory() as tmp:
            sock = Path(tmp) / "worker.sock"

            def fake_cli():
                print(f"argv={sys.argv[1:]} no_cache={os.environ.get('TABETAI_NO_CACHE')}")
                sys.stderr.write("warn\n")

            thread = threading.Thread(
                target=worker.serve,
                kwargs={"sock_path": sock, "idle_s": 5.0, "run_cli": fake_cli, "version": "v1"},
                daemon=True,
            )
            thread.start()
            for _ in range(50):
                if sock.exists():
                    break
                time.sleep(0.02)
            self.assertTrue(sock.exists())
            self.assertEqual(oct(sock.stat().st_mode & 0o777), "0o600")

            # Matching version runs inside warm worker.
            out, err = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, {"TABETAI_WORKER": "1", "TABETAI_WORKER_VERSION": "v1", "TABETAI_NO_CACHE": "1"}), \
                    patch("sys.stdout", out), patch("sys.stderr", err):
                rc = worker.try_run(["search", "--area", "Ginza"], sock_path=sock)
            self.assertEqual(rc, 0)
            self.assertIn("argv=['search', '--area', 'Ginza'] no_cache=1", out.getvalue())
            self.assertEqual(err.getvalue(), "warn\n")
            # Worker environment must not leak TABETAI_NO_CACHE after the call.
            with patch.dict(os.environ, {"TABETAI_WORKER": "1", "TABETAI_WORKER_VERSION": "v1"}), \
                    patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()):
                os.environ.pop("TABETAI_NO_CACHE", None)
                out2 = io.StringIO()
                with patch("sys.stdout", out2):
                    rc2 = worker.try_run(["detail", "--url", "https://example.com"], sock_path=sock)
            self.assertEqual(rc2, 0)
            self.assertIn("no_cache=None", out2.getvalue())

            # Stale version triggers fail-open and clean worker shutdown.
            with patch.dict(os.environ, {"TABETAI_WORKER": "1", "TABETAI_WORKER_VERSION": "v2"}), \
                    patch.object(worker, "spawn_worker") as spawn:
                rc3 = worker.try_run(["search", "--area", "Shinjuku"], sock_path=sock)
            self.assertIsNone(rc3)
            spawn.assert_called_once()
            thread.join(timeout=3.0)
            self.assertFalse(thread.is_alive())
            self.assertFalse(sock.exists())

    def test_idle_timeout_exits_and_removes_socket(self):
        if not hasattr(__import__("socket"), "AF_UNIX"):
            self.skipTest("AF_UNIX not supported")
        with TemporaryDirectory() as tmp:
            sock = Path(tmp) / "idle.sock"
            worker.serve(sock, idle_s=0.1, run_cli=lambda: None, version="v1")
            self.assertFalse(sock.exists())
