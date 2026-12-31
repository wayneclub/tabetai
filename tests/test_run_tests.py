"""The parallel test runner finds every failure and lets no test reach the internet."""
import contextlib
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import textwrap
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_tests  # noqa: E402

RUNNER = Path(run_tests.__file__).read_text(encoding="utf-8")


class RunTestsTest(TestCase):
    def run_suite(self, **files):
        """Runs a copy of the tool on its own small tests folder."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests").mkdir()
            (root / "tools").mkdir()
            tool = root / "tools" / "run_tests.py"
            tool.write_text(RUNNER, encoding="utf-8")
            for name, body in files.items():
                body = textwrap.indent(textwrap.dedent(body).strip(), " " * 8)
                (root / "tests" / f"test_{name}.py").write_text(
                    "import socket, unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n" + body + "\n",
                    encoding="utf-8")
            out = io.StringIO()
            with patch.multiple(run_tests, ROOT=root, TESTS=root / "tests", __file__=str(tool)), \
                    contextlib.redirect_stdout(out):
                return run_tests.main([]), out.getvalue()

    def test_every_file_counts_and_one_failure_fails_the_run(self):
        code, output = self.run_suite(good="pass", bad="self.fail('broken')")
        self.assertEqual(code, 1)
        self.assertIn("Ran 2 tests from 2 files", output)
        self.assertIn("FAILED: test_bad.py", output)
        self.assertEqual(self.run_suite(good="pass")[0], 0)

    def test_a_file_that_fails_only_beside_others_passes_and_is_named(self):
        with TemporaryDirectory() as folder:
            mark = str(Path(folder) / "ran")
            code, output = self.run_suite(good="pass", busy=f"""
                import pathlib
                ran = pathlib.Path({mark!r})
                first = not ran.exists()
                ran.touch()
                self.assertFalse(first, "slow beside others")
            """)
        self.assertEqual(code, 0, output)
        self.assertIn("passed only when run alone: test_busy.py", output)
        self.assertIn("slow beside others", output)

    def test_a_connection_fails_the_test_even_when_the_code_tolerates_it(self):
        code, output = self.run_suite(online="""
            try:
                socket.create_connection(("example.com", 80), 1)
            except BaseException:
                pass
        """)
        self.assertEqual(code, 1)
        self.assertIn("network access blocked: example.com", output)

    def test_a_connection_after_the_verdict_still_fails_the_file(self):
        code, output = self.run_suite(late="""
            import threading, time

            def connect():
                time.sleep(0.5)
                try:
                    socket.create_connection(("example.com", 80), 1)
                except BaseException:
                    pass

            threading.Thread(target=connect).start()
        """)
        self.assertEqual(code, 1, output)
        self.assertIn("network access blocked: example.com", output)

    def test_a_server_on_this_machine_can_be_reached(self):
        code, output = self.run_suite(local="""
            with socket.create_server(("127.0.0.1", 0)) as server:
                socket.create_connection(server.getsockname(), 5).close()
        """)
        self.assertEqual(code, 0, output)
