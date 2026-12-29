"""Answers kept on disk between commands. A damaged, old or unwritable file only means the answer is asked for again.

A file is its expiry time, a line break and the text. Its name is the SHA-256 of the key."""

import hashlib
import json
import os
from pathlib import Path
import threading
import time


def cache_dir():
    """HTTP pause, pace and page cache. TABETAI_CACHE_DIR wins; else the account home."""
    asked = os.environ.get("TABETAI_CACHE_DIR")
    if asked:
        return asked
    try:
        import pwd
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, AttributeError, KeyError, OSError):
        home = os.path.expanduser("~")
    return os.path.join(home, ".cache", "tabetai", "http")


def replace_file(path, data: bytes) -> bool:
    """Write all of a file or none of it, also when several processes write it at once."""
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except OSError:
        return False
    return True


class DiskCache:
    """One folder of answers. TABETAI_NO_CACHE=1 turns it off, unless the owner decides with `enabled`."""

    def __init__(self, folder: str = "", *, directory=None, enabled: bool | None = None):
        self._folder, self._directory, self._enabled = folder, directory, enabled

    def _on(self) -> bool:
        return os.environ.get("TABETAI_NO_CACHE") != "1" if self._enabled is None else self._enabled

    def path(self, key: str) -> Path:
        return Path(self._directory or cache_dir(), self._folder, hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest())

    def read(self, key: str) -> tuple[str, float] | None:
        """The text and the wall-clock time until which it is good."""
        if not self._on():
            return None
        try:
            head, _, body = self.path(key).read_bytes().partition(b"\n")
            expires = float(head)
        except (OSError, ValueError):
            return None
        return (body.decode("utf-8", "replace"), expires) if expires > time.time() else None

    def write(self, key: str, text: str, ttl: float) -> None:
        if self._on():
            replace_file(self.path(key), f"{time.time() + ttl}\n".encode() + text.encode("utf-8", "replace"))

    def read_json(self, key: str):
        found = self.read(key)
        try:
            return json.loads(found[0]) if found else None
        except ValueError:
            return None

    def write_json(self, key: str, value, ttl: float) -> None:
        self.write(key, json.dumps(value, ensure_ascii=False), ttl)
