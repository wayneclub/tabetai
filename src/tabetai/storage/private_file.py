"""Owner-only JSON files in the user's workspace; never uploaded or logged."""

import os
from pathlib import Path

from tabetai.private_json import MAX_BYTES, decode, save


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


def delete(path):
    path = Path(path)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed
