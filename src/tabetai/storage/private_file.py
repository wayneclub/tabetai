"""Owner-only JSON files in the user's workspace; never uploaded or logged."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from tabetai.storage.food_knowledge import decode

MAX_BYTES = 4 * 1024 * 1024


def workspace(name):
    return Path(os.path.expanduser("~/workspace")) / name


def load(path, default):
    path = Path(path)
    if not path.exists():
        return default
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"private data file {path} is too large; nothing was overwritten")
    try:
        data = decode(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"corrupt data file {path}: fix or delete it; nothing was overwritten") from error
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] not in (1, 2):
        raise ValueError(f"unsupported data file {path}: expected schema_version 1 or 2; nothing was overwritten")
    return {**default, **data, "schema_version": 2}


def save(path, data, *, durable=True):
    """Atomic replace; the file is never readable by other local users."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        temporary = Path(handle.name)
        try:
            os.chmod(temporary, 0o600)
            handle.write(text + "\n")
            handle.flush()
            if durable:
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise


def delete(path):
    path = Path(path)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed
