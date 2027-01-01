"""Neutral, standard-library-only strict JSON and owner-private atomic writer.

Shared by local overlays and private storage. No application data model,
provider request, cache key, or editorial knowledge dependency.
"""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

MAX_BYTES = 4 * 1024 * 1024


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(text):
    def invalid(value):
        raise ValueError(f"Non-finite JSON number: {value}")
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=invalid)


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
