"""Prototype: keep `prewarm` and `recommend` warm between commands. Off unless ``TABETAI_WORKER=1``.

One background process keeps open connections, pages already read and the loaded application, and
paces every search that runs in it together. Only public, read-only searches use it. Dietary needs
come with each command and are never kept.

The socket name holds a hash of the code, the settings and the folder. Every command in one worker
therefore agrees on them, so several can run at once, and new code starts a new worker while the old
one finishes and leaves when idle.

A command runs once. The worker says it is ready, the caller answers "go", and only then does it
start. Before "go" the caller may run the command itself. After it, the caller waits: a second run
would send every request to the provider again.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import threading
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

COMMANDS = frozenset({"prewarm", "recommend"})
# These read the caller's stdin or restart its own command line. argparse also takes shortened flags.
_OWN_PROCESS = ("--sel", "--det")
IDLE_S = 300.0
MOST_MEMORY = 400 * 1024 * 1024
CONNECT_S = 0.2
READY_S = 0.5
START_S = 3.0  # how long `prewarm` waits for a new worker. Nobody waits for `prewarm`.
_MAX_LINE = 16 * 1024 * 1024
_LONGEST_PATH = 100  # macOS allows 104 bytes for a socket path


def enabled() -> bool:
    return (os.environ.get("TABETAI_WORKER") == "1" and os.environ.get("TABETAI_NO_CACHE") != "1"
            and hasattr(socket, "AF_UNIX") and fcntl is not None)


def eligible(argv: list[str]) -> bool:
    return (bool(argv) and argv[0] in COMMANDS and not ({"-h", "--help"} & set(argv))
            and not any(str(arg).startswith(_OWN_PROCESS) for arg in argv))


def _identity() -> str:
    """Everything two commands must share to run in one process."""
    root = Path(__file__).resolve().parent
    # Not sys.executable: one Python has several paths, and a detached run may be started by another.
    digest = hashlib.sha256(f"{os.path.realpath(sys.prefix)}\n{sys.version}\n{root}\n{os.getcwd()}\n".encode())
    for name in sorted(os.environ):
        if name.startswith("TABETAI_") and not name.startswith("TABETAI_WORKER") or name.lower().endswith("_proxy"):
            digest.update(f"{name}={os.environ[name]}\n".encode("utf-8", "surrogateescape"))
    for path in sorted(path for kind in ("*.py", "*.json") for path in root.rglob(kind)):
        try:
            st = path.stat()
        except OSError:
            continue
        digest.update(f"{path.relative_to(root)}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return digest.hexdigest()[:8]


def socket_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    base = Path(runtime) / "tabetai" if runtime else Path.home() / ".cache" / "tabetai" / "run"
    return base / f"worker-{_identity()}.sock"


def _private(folder: Path) -> bool:
    """Create the folder for this user alone. False when somebody else owns it."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    found = folder.lstat()
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
        return False
    folder.chmod(0o700)
    return True


def _send(sock: socket.socket, payload: dict) -> None:
    sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))


def _receive(lines) -> dict | None:
    """The next message, or None when the other side is gone."""
    raw = lines.readline(_MAX_LINE)
    try:
        data = json.loads(raw) if raw.endswith(b"\n") else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def spawn_worker(path: Path) -> bool:
    """Start a worker in the background. A spare one leaves by itself."""
    src_root = str(Path(__file__).resolve().parent.parent)
    paths = [src_root, *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]
    try:
        if not _private(path.parent):
            return False
        subprocess.Popen(
            [sys.executable, "-m", "tabetai.worker", str(path)],
            env={**os.environ, "TABETAI_WORKER": "0", "PYTHONPATH": os.pathsep.join(dict.fromkeys(paths))},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False  # the caller runs by itself
    return True


def _connect(sock, path, wait):
    """Reach the worker, starting one when there is none."""
    sock.settimeout(CONNECT_S)
    if sock.connect_ex(str(path)) == 0:
        return True
    if not spawn_worker(path) or not wait:
        return False
    deadline = time.monotonic() + START_S
    while time.monotonic() < deadline:
        if sock.connect_ex(str(path)) == 0:
            return True
        time.sleep(0.02)
    return False


def try_run(argv: list[str], *, path: Path | None = None, out=None, err=None) -> int | None:
    """Run one eligible command in the worker.

    Returns its exit code, or ``None`` when it has not run and the caller should run it."""
    if not enabled() or not eligible(argv):
        return None
    out, err = out or sys.stdout, err or sys.stderr
    path = path or socket_path()
    if len(os.fsencode(path)) > _LONGEST_PATH:
        return None
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        try:
            if not _connect(sock, path, wait=argv[0] == "prewarm"):
                return None
            with sock.makefile("rb") as lines:
                sock.settimeout(READY_S)
                _send(sock, {"argv": list(argv)})
                if not (_receive(lines) or {}).get("ready"):
                    return None
                _send(sock, {"go": True})
                return _follow(sock, lines, out, err)
        except OSError:
            return None  # without "go" the worker drops the command


def _follow(sock, lines, out, err) -> int:
    """Pass the output on until the command ends. A worker that dies closes the socket."""
    sock.settimeout(None)
    while True:
        try:
            part = _receive(lines)
        except OSError:
            part = None
        if part is None:
            err.write("The background search stopped before it finished. Run the command again.\n")
            return 1
        if "returncode" in part:
            return part["returncode"]
        for name, stream in (("out", out), ("err", err)):
            if name in part:
                stream.write(part[name])
                stream.flush()


class _Stream(io.TextIOBase):
    """Pass complete lines and flushed text to the caller at once."""

    def __init__(self, sock, name):
        self._sock, self._name, self._text = sock, name, []

    def writable(self):
        return True

    def write(self, text):
        self._text.append(text)
        if "\n" in text:
            self.flush()
        return len(text)

    def flush(self):
        text, self._text = "".join(self._text), []
        if text:
            _send(self._sock, {self._name: text})


class _PerCommand(io.TextIOBase):
    """`print` in a command's thread reaches its own caller. Other threads have no reader."""

    def __init__(self, name):
        self._name = name

    def writable(self):
        return True

    def write(self, text):
        stream = getattr(_own, self._name, None)
        return stream.write(text) if stream else len(text)

    def flush(self):
        if stream := getattr(_own, self._name, None):
            stream.flush()


_own = threading.local()


def _load():
    """Import what a search needs, so the first one does not wait for it."""
    import tabetai.application.host.card_assist  # noqa: F401
    import tabetai.application.host.media  # noqa: F401
    import tabetai.application.integration.combined  # noqa: F401
    import tabetai.application.recommendation  # noqa: F401
    import tabetai.presentation.muse.compare  # noqa: F401
    import tabetai.presentation.muse.recommendation  # noqa: F401
    from tabetai.cli import main
    from tabetai.commands.warmup import warm
    from tabetai.providers import registry
    from tabetai.providers.transport.keepalive import warm_sellers
    registry.resolve("tabelog").catalog()
    registry.beside("tabelog")  # loads every other platform, sends nothing

    def run(argv):
        if warm(argv) == "JP" and argv[0] == "prewarm":  # it cannot know whether the search will ask the others too
            warm_sellers("tabelog")
        main(argv)
    return run


def _forget_refusals():
    """A new process may ask again after a refusal. Pauses on disk still count."""
    from tabetai.localization.translate import reload_local
    from tabetai.providers.transport import browser_http
    from tabetai.providers.transport.http import client
    from tabetai.providers.transport.images import image_client

    client.resume()
    image_client.resume()
    browser_http.resume()
    reload_local()


def _memory() -> int:
    """The most memory this process has used, in bytes."""
    import resource
    used = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return used if sys.platform == "darwin" else used * 1024


def _execute(argv, sock, run_cli) -> None:
    _own.out, _own.err = out, err = _Stream(sock, "out"), _Stream(sock, "err")
    code = 0
    with sock:
        try:
            try:
                run_cli([str(arg) for arg in argv])
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (1 if exc.code else 0)
            except Exception as exc:
                code = 1
                err.write(f"{type(exc).__name__}: {exc}\n")
            out.flush()
            err.flush()
            _send(sock, {"returncode": code})
        except OSError:
            pass  # the caller is gone


def serve(path: Path, *, idle_s: float = IDLE_S, run_cli=None, most_memory: int = MOST_MEMORY) -> None:
    """Answer commands on this socket until idle or grown too large. One worker per socket."""
    path = Path(path)
    if not _private(path.parent):
        return
    with open(f"{path}.lock", "w") as owner:
        try:
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return  # another worker owns this socket
        # Only the owner may remove the socket, so this one was left by a worker that crashed.
        path.unlink(missing_ok=True)
        run_cli = run_cli or _load()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(path))
            path.chmod(0o600)
            server.listen(8)
            try:
                _accept(server, idle_s, run_cli, most_memory)
            finally:
                path.unlink(missing_ok=True)


def _accept(server, idle_s, run_cli, most_memory) -> None:
    server.settimeout(min(1.0, max(0.05, idle_s)))
    last_active, running = time.monotonic(), []
    while True:
        if running:
            running = [thread for thread in running if thread.is_alive()]
            last_active = time.monotonic()
        full = _memory() > most_memory
        if not running and (full or time.monotonic() - last_active >= idle_s):
            return
        try:
            conn, _ = server.accept()
        except TimeoutError:
            continue
        handed_over = False
        try:
            conn.settimeout(READY_S)
            with conn.makefile("rb") as lines:
                argv = (_receive(lines) or {}).get("argv")
                if full or not isinstance(argv, list) or not eligible(argv):
                    _send(conn, {"ready": False})
                    continue
                _send(conn, {"ready": True})
                if not (_receive(lines) or {}).get("go"):
                    continue
            conn.settimeout(None)
            _forget_refusals()
            running.append(threading.Thread(target=_execute, args=(argv, conn, run_cli)))
            running[-1].start()
            handed_over = True
        except OSError:
            continue
        finally:
            if not handed_over:
                conn.close()


if __name__ == "__main__":
    sys.stdout, sys.stderr = _PerCommand("out"), _PerCommand("err")
    serve(Path(sys.argv[1]), idle_s=float(os.environ.get("TABETAI_WORKER_IDLE_S", IDLE_S)))
