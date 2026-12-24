"""Optional, fail-open Unix domain socket worker for multi-turn CLI sessions.

Opt-in with ``TABETAI_WORKER=1``. Only read-only lookup commands are routed to
the worker. Call #1 spawns the worker in the background and runs directly (zero
added latency); calls #2..N reuse the already-imported modules and warm HTTPS
connections. The worker exits cleanly after an idle timeout and is never used
for account or reservation mutations.
"""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

READ_COMMANDS = frozenset({"recommend", "search", "detail", "vacancy", "booking-check", "gallery"})
DEFAULT_IDLE_S = 120.0
CONNECT_TIMEOUT_S = 0.2
CALL_TIMEOUT_S = 60.0
_MAX_LINE = 16 * 1024 * 1024


def enabled() -> bool:
    return os.environ.get("TABETAI_WORKER") == "1" and hasattr(socket, "AF_UNIX")


def eligible(argv: list[str]) -> bool:
    return bool(argv) and argv[0] in READ_COMMANDS and not ({"-h", "--help"} & set(argv))


def socket_path() -> Path:
    base = Path(os.environ.get("TABETAI_CACHE_DIR") or os.path.expanduser("~/.cache/tabetai"))
    return base / "worker.sock"


def code_version() -> str:
    """Fast fingerprint so code changes retire stale workers automatically."""
    override = os.environ.get("TABETAI_WORKER_VERSION")
    if override:
        return override
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        try:
            st = path.stat()
            digest.update(f"{path.relative_to(root)}:{st.st_mtime_ns}:{st.st_size}\n".encode())
        except OSError:
            continue
    return digest.hexdigest()[:16]


def _safe_env() -> dict[str, str]:
    return {
        k: v
        for k, v in os.environ.items()
        if k.startswith("TABETAI_") and not k.startswith("TABETAI_WORKER")
    }


def _send_line(sock: socket.socket, payload: dict) -> None:
    sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))


def _recv_line(sock: socket.socket) -> dict | None:
    chunks = []
    total = 0
    while total < _MAX_LINE:
        chunk = sock.recv(65536)
        if not chunk:
            break
        nl = chunk.find(b"\n")
        if nl != -1:
            chunks.append(chunk[:nl])
            break
        chunks.append(chunk)
        total += len(chunk)
    raw = b"".join(chunks).strip()
    if not raw:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def spawn_worker(sock_path: Path | None = None) -> None:
    """Start the worker detached in the background without blocking the caller."""
    path = sock_path or socket_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TABETAI_WORKER": "0"}
    src_root = str(Path(__file__).resolve().parent.parent)
    existing = env.get("PYTHONPATH", "")
    if src_root not in existing.split(os.pathsep):
        env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing}" if existing else src_root
    subprocess.Popen(
        [sys.executable, "-m", "tabetai.worker", str(path)],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def try_run(argv: list[str], *, sock_path: Path | None = None) -> int | None:
    """Run one eligible command through the warm worker.

    Returns the integer exit code on success, or ``None`` if the caller should
    fall back to running directly in-process."""
    if not enabled() or not eligible(argv):
        return None
    path = sock_path or socket_path()
    if not path.exists():
        try:
            spawn_worker(path)
        except OSError:
            pass
        return None
    version = code_version()
    req = {"version": version, "argv": list(argv), "cwd": os.getcwd(), "env": _safe_env()}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(CONNECT_TIMEOUT_S)
            sock.connect(str(path))
            sock.settimeout(CALL_TIMEOUT_S)
            _send_line(sock, req)
            reply = _recv_line(sock)
    except OSError:
        try:
            spawn_worker(path)
        except OSError:
            pass
        return None
    if not reply or reply.get("busy"):
        return None
    if reply.get("stale"):
        try:
            spawn_worker(path)
        except OSError:
            pass
        return None
    out = reply.get("stdout") or ""
    err = reply.get("stderr") or ""
    if out:
        sys.stdout.write(out)
        sys.stdout.flush()
    if err:
        sys.stderr.write(err)
        sys.stderr.flush()
    code = reply.get("returncode")
    return int(code) if isinstance(code, int) else 0


def _execute(req: dict, run_cli) -> dict:
    old_argv = sys.argv
    old_cwd = os.getcwd()
    old_env = {k: os.environ.get(k) for k in list(os.environ) if k.startswith("TABETAI_")}
    req_env = req.get("env") if isinstance(req.get("env"), dict) else {}
    out_buf, err_buf = io.StringIO(), io.StringIO()
    code = 0
    try:
        for k in list(os.environ):
            if k.startswith("TABETAI_") and not k.startswith("TABETAI_WORKER"):
                os.environ.pop(k, None)
        for k, v in req_env.items():
            if isinstance(k, str) and k.startswith("TABETAI_") and isinstance(v, str):
                os.environ[k] = v
        cwd = req.get("cwd")
        if isinstance(cwd, str) and os.path.isdir(cwd):
            os.chdir(cwd)
        sys.argv = ["tabetai", *(str(a) for a in (req.get("argv") or []))]
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            try:
                run_cli()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (1 if exc.code else 0)
            except Exception as exc:
                code = 1
                err_buf.write(f"{type(exc).__name__}: {exc}\n")
    finally:
        sys.argv = old_argv
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
        for k in list(os.environ):
            if k.startswith("TABETAI_") and not k.startswith("TABETAI_WORKER"):
                os.environ.pop(k, None)
        for k, v in old_env.items():
            if v is not None:
                os.environ[k] = v
    return {"returncode": code, "stdout": out_buf.getvalue(), "stderr": err_buf.getvalue()}


def serve(sock_path: Path, *, idle_s: float = DEFAULT_IDLE_S, run_cli=None, version: str | None = None) -> None:
    """Serve read-only CLI invocations on a Unix socket until idle timeout or stale version."""
    sock_path = Path(sock_path)
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    if sock_path.exists():
        try:
            sock_path.unlink()
        except OSError:
            pass
    my_version = version or code_version()
    if run_cli is None:
        from tabetai.cli import main as run_cli
    exec_lock = threading.Lock()
    stop_event = threading.Event()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    os.chmod(sock_path, 0o600)
    server.listen(4)
    server.settimeout(min(1.0, max(0.05, idle_s)))
    last_active = time.monotonic()
    try:
        while not stop_event.is_set():
            if time.monotonic() - last_active >= idle_s:
                break
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(5.0)
                req = _recv_line(conn)
                if not req:
                    continue
                if req.get("version") != my_version:
                    _send_line(conn, {"stale": True})
                    stop_event.set()
                    continue
                if not eligible(req.get("argv") or []):
                    _send_line(conn, {"busy": True})
                    continue
                if not exec_lock.acquire(blocking=False):
                    _send_line(conn, {"busy": True})
                    continue
                try:
                    last_active = time.monotonic()
                    reply = _execute(req, run_cli)
                    _send_line(conn, reply)
                except OSError:
                    pass
                finally:
                    last_active = time.monotonic()
                    exec_lock.release()
    finally:
        server.close()
        try:
            sock_path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    idle = float(os.environ.get("TABETAI_WORKER_IDLE_S", DEFAULT_IDLE_S))
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else socket_path()
    serve(target, idle_s=idle)
