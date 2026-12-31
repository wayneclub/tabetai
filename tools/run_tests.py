#!/usr/bin/env python3
"""Run the unit tests in parallel, one process per test file, without network access.

Usage: python3 tools/run_tests.py [test_file.py ...]

It runs the same tests as `python3 -m unittest discover -s tests`. A test that
connects to anything but this machine fails here, instead of passing or failing
in CI with the state of someone else's website. Every file starts with an empty
Tabetai cache, so a page saved by earlier use cannot hide such a test.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
FILE_TIMEOUT = 300
BLOCKED = "network access blocked: "
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "::", "", None}


class NetworkBlocked(BaseException):
    """Not an Exception, so that code which tolerates network errors cannot hide it."""


def _is_address(host: object) -> bool:
    try:
        ipaddress.ip_address(host.decode() if isinstance(host, bytes) else host)
    except ValueError:
        return False
    return True


def _block_network() -> list[str]:
    attempts: list[str] = []
    resolve = socket.getaddrinfo
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def check(host: object) -> None:
        name = host.decode() if isinstance(host, bytes) else host
        if name not in LOCAL_HOSTS:
            attempts.append(str(name))
            # Written at once: work left in the background may come after the verdict.
            os.write(2, f"\n{BLOCKED}{name}\n".encode())
            raise NetworkBlocked(f"a unit test tried to reach {name}")

    def guarded_resolve(host, *args, **kwargs):
        if not _is_address(host):  # Reading a numeric address sends nothing.
            check(host)
        return resolve(host, *args, **kwargs)

    def guarded_connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return connect(self, address)

    def guarded_connect_ex(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return connect_ex(self, address)

    socket.getaddrinfo = guarded_resolve
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    return attempts


def _run_child(name: str) -> int:
    attempts = _block_network()
    suite = unittest.defaultTestLoader.discover(str(TESTS), pattern=name)
    result = unittest.TextTestRunner().run(suite)
    return 0 if result.wasSuccessful() and not attempts else 1


def _run_file(name: str) -> tuple[str, int, int, float, str]:
    started = time.monotonic()
    path = os.pathsep.join(filter(None, [str(ROOT / "src"), str(ROOT), os.environ.get("PYTHONPATH")]))
    try:
        with TemporaryDirectory(prefix="tabetai-tests-", ignore_cleanup_errors=True) as cache:
            done = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--child", name],
                cwd=ROOT, env={**os.environ, "PYTHONPATH": path, "TABETAI_CACHE_DIR": cache, "TABETAI_PAUSE_DIR": ""},
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=FILE_TIMEOUT,
            )
        code, output = done.returncode, done.stdout
    except subprocess.TimeoutExpired as error:
        partial = error.stdout or b""
        output = partial.decode(errors="replace") if isinstance(partial, bytes) else partial
        code, output = 1, f"{output}\ntimed out after {FILE_TIMEOUT} seconds"
    if BLOCKED in output:
        code = code or 1
    count = re.search(r"^Ran (\d+) tests? in", output, re.MULTILINE)
    if count is None:
        code = code or 1
    return name, code, int(count[1]) if count else 0, time.monotonic() - started, output


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["--child"]:
        return _run_child(arguments[1])
    known = {path.name: path.stat().st_size for path in TESTS.glob("test*.py")}
    names = [Path(argument).name for argument in arguments] or sorted(known, key=known.get, reverse=True)
    unknown = [name for name in names if name not in known]
    if unknown or not names:
        print(f"no such test file: {', '.join(unknown) or TESTS}", file=sys.stderr)
        return 2
    started = time.monotonic()
    with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
        results = list(pool.map(_run_file, names))
    # Some tests limit how long the code may take, and files that run together slow each
    # other down. A file that failed beside others counts only when it also fails alone.
    if len(results) > 1:
        for index, result in enumerate(results):
            if result[1]:
                results[index] = _run_file(result[0])
                if not results[index][1]:
                    print(f"passed only when run alone: {result[0]}\n{result[4].rstrip()}\n")
    failed = [result for result in results if result[1]]
    for name, _, _, _, output in failed:
        print(f"\n===== {name} =====\n{output.rstrip()}")
    for name, _, _, seconds, _ in sorted(results, key=lambda result: -result[3])[:3]:
        print(f"slowest: {name} {seconds:.1f}s")
    total = sum(result[2] for result in results)
    print(f"Ran {total} tests from {len(results)} files in {time.monotonic() - started:.1f}s")
    print(f"FAILED: {', '.join(result[0] for result in failed)}" if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
