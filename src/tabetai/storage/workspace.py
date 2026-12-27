"""Read and atomically replace local workspace JSON, respecting legacy paths."""

import json
import os
import tempfile
import time
from contextlib import contextmanager

try:
    import fcntl
except ImportError:  # Windows, where only one command at a time is safe
    fcntl = None

LOCK_WAIT_S = 10


def data_file(new_name, legacy_name):
    new = os.path.expanduser(f"~/workspace/{new_name}")
    legacy = os.path.expanduser(f"~/workspace/{legacy_name}")
    # Renamed from tabemasu: keep reading existing local data in place.
    return new if os.path.exists(new) or not os.path.exists(legacy) else legacy


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError(f"corrupt data file {path}: fix or delete it; nothing was overwritten")
        if not isinstance(data, dict):
            raise ValueError(f"corrupt data file {path}: expected a JSON object")
        for k, v in default.items():
            data.setdefault(k, v)
        return data
    return dict(default)


def save_json(path, data):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    # A name of its own: two commands that share one would replace each other's half-written file.
    handle, tmp = tempfile.mkstemp(dir=folder, prefix=f".{os.path.basename(path)}.")
    try:
        with open(handle, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)  # atomic: a crash never truncates the only copy
    except BaseException:
        os.unlink(tmp)
        raise


@contextmanager
def locked(path):
    """Hold a file from its read to its write, so no other command's change is lost in between.

    The lock file stays: removing it would let two commands hold different locks."""
    if fcntl is None:
        yield
        return
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(f"{path}.lock", "w") as owner:
        give_up = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > give_up:
                    raise ValueError(f"{path} is in use by another command; nothing was saved") from None
                time.sleep(0.02)
            except OSError:
                break  # this file system has no locks; saving still beats losing the booking
        yield  # closing the file releases it
