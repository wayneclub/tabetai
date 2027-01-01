"""Explicit local-preview database reader and opt-in private trust cache.

No network transport is present. A preview accepts a canonical manifest next
to food.db, persists the monotonic high-water/deny union before any replacement
data, and opens a fully validated byte snapshot. The cache is a separate
namespace from historic canary caches; no legacy/user files are removed.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import secrets
import stat
import time

try:
    import fcntl
except ImportError:
    fcntl = None

from tabetai.knowledge.catalog import (
    DB_FILENAME, MANIFEST_FILENAME, KnowledgeCatalog, read_release_file, verify_db_bytes,
)
from tabetai.knowledge.db_schema import (
    MAX_CACHE_BYTES, MAX_DB_BYTES, MAX_MANIFEST_BYTES, CatalogError, canonical_bytes,
    decode_json, hash_ok, parse_manifest, positive, require,
)

_NAMESPACE = "knowledge-preview-v2"
_STATE = "state.json"
_MARKER = "trust.initialized"
_MARKER_BODY = b"knowledge-preview-v2\n"
_STATE_MAX = 512 * 1024
_ENTRY_MAX = 4096
_LOCK_WAIT = 10


@dataclass(frozen=True)
class CatalogLoadResult:
    catalog: KnowledgeCatalog | None
    status: str
    reason: str | None = None


def _sha(raw):
    return sha256(raw).hexdigest()


def _no_cache():
    return os.environ.get("TABETAI_NO_CACHE") == "1"


def _empty():
    return {"schema_version": 2, "channel": "local_preview", "sequence": 0,
            "manifest_sha256": None, "withdrawals": [], "active": [], "blocked": False}


def _parse_state(raw):
    try:
        obj = decode_json(raw, _STATE_MAX)
        require(type(obj) is dict and set(obj) == set(_empty()) and canonical_bytes(obj) == raw,
                "trust_state_corrupt")
        require(type(obj["schema_version"]) is int and obj["schema_version"] == 2
                and obj["channel"] == "local_preview" and positive(obj["sequence"])
                and hash_ok(obj["manifest_sha256"]) and type(obj["blocked"]) is bool,
                "trust_state_corrupt")
        denies, active = obj["withdrawals"], obj["active"]
        require(type(denies) is list and all(hash_ok(x) for x in denies)
                and denies == sorted(set(denies)) and type(active) is list and len(active) <= 2
                and all(hash_ok(x) for x in active) and len(set(active)) == len(active),
                "trust_state_corrupt")
        return obj
    except (ValueError, TypeError, OverflowError, RecursionError) as error:
        raise CatalogError("trust_state_corrupt") from error


def _private(info):
    return hasattr(os, "getuid") and info.st_uid == os.getuid() and not info.st_mode & 0o077


def _regular(info):
    return _private(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _flags():
    require(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY") and hasattr(os, "getuid"),
            "cache_safety_unavailable")
    return os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)


@contextmanager
def _directory(path, *, parent=None, create=False):
    flags = _flags() | os.O_DIRECTORY
    if create:
        try:
            os.mkdir(path, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(path, flags, dir_fd=parent)
    try:
        info = os.fstat(fd)
        require(stat.S_ISDIR(info.st_mode) and _private(info), "unsafe_cache_directory")
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _scope(cache_dir, *, create=False, lock=False):
    # No implicit parent creation beyond the explicitly selected cache
    # directory. Existing paths must already be private, not chmod'ed.
    with _directory(Path(cache_dir).absolute(), create=create) as outer:
        with _directory(_NAMESPACE, parent=outer, create=create) as root:
            if lock:
                require(fcntl is not None, "cache_lock_unavailable")
                deadline = time.monotonic() + _LOCK_WAIT
                while True:
                    try:
                        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise CatalogError("cache_lock_timeout") from None
                        time.sleep(0.02)
            try:
                yield _Cache(root)
            finally:
                if lock:
                    fcntl.flock(root, fcntl.LOCK_UN)


def _read(parent, name, limit):
    try:
        fd = os.open(name, _flags(), dir_fd=parent)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as handle:
        before = os.fstat(handle.fileno())
        require(_regular(before) and 0 < before.st_size <= limit, "unsafe_cache_file")
        raw = handle.read(limit + 1)
        after = os.fstat(handle.fileno())
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        def version(info):
            return (info.st_dev, info.st_ino, info.st_nlink, info.st_size,
                    info.st_mtime_ns, info.st_ctime_ns, info.st_mode)
        require(len(raw) == before.st_size and len(raw) <= limit and _regular(current)
                and version(before) == version(after) == version(current), "cache_file_changed")
        return raw


def _atomic(root, name, raw):
    try:
        existing = os.stat(name, dir_fd=root, follow_symlinks=False)
        require(_regular(existing), "unsafe_cache_file")
    except FileNotFoundError:
        pass
    temp = ".stage-" + secrets.token_hex(16)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=root)
    info = os.fstat(fd)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fchmod(handle.fileno(), 0o600)
            os.fsync(handle.fileno())
        os.replace(temp, name, src_dir_fd=root, dst_dir_fd=root)
        os.fsync(root)
    finally:
        try:
            now = os.stat(temp, dir_fd=root, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if _regular(now) and (now.st_dev, now.st_ino) == (info.st_dev, info.st_ino):
                os.unlink(temp, dir_fd=root)


class _Cache:
    def __init__(self, root):
        self.root = root

    def size(self):
        total = 0
        with os.scandir(self.root) as entries:
            for index, entry in enumerate(entries):
                require(index < _ENTRY_MAX, "cache_capacity")
                info = entry.stat(follow_symlinks=False)
                require(_regular(info), "unsafe_cache_file")
                total += info.st_size
        return total

    def state(self):
        try:
            raw = _read(self.root, _STATE, _STATE_MAX)
            marker = _read(self.root, _MARKER, 64)
            if raw is not None:
                require(marker == _MARKER_BODY, "trust_state_corrupt")
                return _parse_state(raw)
            require(marker is None, "trust_state_missing")
            with os.scandir(self.root) as entries:
                require(next(entries, None) is None, "trust_state_missing")
            return _empty()
        except (OSError, ValueError, RecursionError, OverflowError) as error:
            if isinstance(error, CatalogError) and str(error) == "trust_state_missing":
                raise
            raise CatalogError("trust_state_corrupt") from error

    def save_state(self, state):
        raw = canonical_bytes(state)
        marker = _read(self.root, _MARKER, 64)
        require(marker in (None, _MARKER_BODY), "trust_state_corrupt")
        extra = len(_MARKER_BODY) if marker is None else 0
        require(len(raw) <= _STATE_MAX and self.size() + len(raw) + extra <= MAX_CACHE_BYTES,
                "trust_state_capacity")
        if marker is None:
            _atomic(self.root, _MARKER, _MARKER_BODY)
        _atomic(self.root, _STATE, raw)

    def _name(self, kind, digest):
        require(kind in ("manifest", "database") and hash_ok(digest), "invalid cache digest key")
        return kind + "-" + digest + (".json" if kind == "manifest" else ".db")

    def blob(self, kind, digest):
        name = self._name(kind, digest)
        limit = MAX_MANIFEST_BYTES if kind == "manifest" else MAX_DB_BYTES
        try:
            raw = _read(self.root, name, limit)
            return raw if raw is not None and _sha(raw) == digest else None
        except (OSError, ValueError):
            return None

    def save_blob(self, kind, raw):
        digest = _sha(raw)
        name = self._name(kind, digest)
        limit = MAX_MANIFEST_BYTES if kind == "manifest" else MAX_DB_BYTES
        if self.blob(kind, digest) == raw:
            return
        # Reserve room for an atomic replacement trust ledger independently
        # of artifact churn; no destructive eviction of unknown files.
        require(0 < len(raw) <= limit and self.size() + len(raw) <= MAX_CACHE_BYTES - _STATE_MAX,
                "cache_capacity")
        _atomic(self.root, name, raw)


def _read_trust(cache_dir):
    try:
        with _scope(cache_dir) as cache:
            return cache.state()
    except FileNotFoundError:
        return _empty()
    except OSError as error:
        raise CatalogError("cache_unavailable") from error


def _authorizer(cache_dir, accepted, manifest, *, strict_sequence=False):
    # In-flight catalogs stay pinned to the selected DB. An already-known
    # or concurrently observed withdrawal must cut off later reads.
    base_denies = set(accepted["withdrawals"])
    def authorize(digest):
        require(digest not in base_denies and not accepted["blocked"], "preview_database_withdrawn")
        if cache_dir is None:
            return
        current = _read_trust(cache_dir)
        require(not current["blocked"] and digest not in current["withdrawals"]
                and current["sequence"] >= accepted["sequence"], "preview_trust_changed")
        if current["sequence"] == accepted["sequence"]:
            # No-cache may have observed a new trust revision that it did
            # not persist; see the separate pre-return read in that path.
            require(current["manifest_sha256"] == accepted["manifest_sha256"], "preview_trust_changed")
        if strict_sequence:
            require(current["sequence"] <= manifest["sequence"], "preview_trust_changed")
    return authorize


def _ephemeral_authorizer(cache_dir, initial, accepted, manifest):
    # No-cache must not persist a new high-water. Compare existing state
    # only against the trust already there at invocation start.
    denies = set(accepted["withdrawals"])
    def authorize(digest):
        require(digest not in denies and not accepted["blocked"], "preview_database_withdrawn")
        if cache_dir is None:
            return
        current = _read_trust(cache_dir)
        require(not current["blocked"] and digest not in current["withdrawals"]
                and current["sequence"] >= initial["sequence"]
                and current["sequence"] <= manifest["sequence"], "preview_trust_changed")
        if current["sequence"] == initial["sequence"]:
            require(current["manifest_sha256"] == initial["manifest_sha256"], "preview_trust_changed")
        if current["sequence"] == manifest["sequence"]:
            require(current["manifest_sha256"] == accepted["manifest_sha256"], "preview_trust_changed")
    return authorize


def _accepted(state, manifest, raw):
    sequence, digest = manifest["sequence"], _sha(raw)
    require(not state["blocked"], "trust_state_blocked")
    require(sequence >= state["sequence"], "sequence_replay")
    if sequence == state["sequence"]:
        require(digest == state["manifest_sha256"], "same_sequence_conflict")
    return {**state, "sequence": sequence, "manifest_sha256": digest,
            "withdrawals": sorted(set(state["withdrawals"]) | set(manifest["withdrawals"]))}


def _manifest(root):
    try:
        raw, _ = read_release_file(root, MANIFEST_FILENAME, MAX_MANIFEST_BYTES)
    except CatalogError as error:
        raise CatalogError("manifest_unavailable") from error
    try:
        manifest = parse_manifest(raw)
        require(manifest["channel"] == "local_preview", "preview_channel_mismatch")
    except CatalogError as error:
        raise CatalogError(str(error) if str(error) == "preview_channel_mismatch" else "invalid_manifest") from error
    return manifest, raw


def _db_source(root, manifest):
    try:
        raw, _ = read_release_file(root, DB_FILENAME, MAX_DB_BYTES)
        verify_db_bytes(manifest, raw)
        return raw
    except CatalogError as error:
        raise CatalogError("database_unavailable") from error


def _stored_manifest(cache, digest):
    raw = cache.blob("manifest", digest)
    if raw is None:
        return None
    try:
        obj = parse_manifest(raw)
        require(obj["channel"] == "local_preview", "preview_channel_mismatch")
        return obj, raw
    except CatalogError:
        return None


def _allowed(manifest, state):
    return manifest["db"]["sha256"] not in set(state["withdrawals"]) and (
        manifest["db"]["sha256"] not in manifest["withdrawals"])


def _persist_acceptance(cache, old, accepted):
    # Do not activate stale pointers whose database is denied. No deletion
    # of physical cache bytes or user files is performed.
    kept = []
    for digest in accepted["active"]:
        stored = _stored_manifest(cache, digest)
        if stored is not None and _allowed(stored[0], accepted):
            kept.append(digest)
    accepted = {**accepted, "active": kept}
    if accepted != old:
        try:
            cache.save_state(accepted)
        except (CatalogError, OSError):
            # If the deny union exceeds bounds, best effort persist a
            # permanent blocking state rather than silently recover old data.
            blocked = {**old, "sequence": accepted["sequence"],
                       "manifest_sha256": accepted["manifest_sha256"], "active": [], "blocked": True}
            try:
                cache.save_state(blocked)
            except (CatalogError, OSError):
                pass
            raise CatalogError("trust_state_write_failed") from None
    return accepted


def _recover(cache, cache_dir, state, reason):
    if state["blocked"] or reason in ("trust_state_corrupt", "trust_state_missing", "trust_state_write_failed"):
        return CatalogLoadResult(None, "unavailable", reason)
    for digest in state["active"]:
        stored = _stored_manifest(cache, digest)
        if stored is None:
            continue
        manifest, raw = stored
        if (manifest["sequence"] > state["sequence"] or
            (manifest["sequence"] == state["sequence"] and digest != state["manifest_sha256"])
                or not _allowed(manifest, state)):
            continue
        data = cache.blob("database", manifest["db"]["sha256"])
        if data is None:
            continue
        try:
            catalog = KnowledgeCatalog.from_bytes(raw, data, authorize=_authorizer(cache_dir, state, manifest))
            return CatalogLoadResult(catalog, "fallback", reason)
        except CatalogError:
            continue
    return CatalogLoadResult(None, "unavailable", reason)


def _load_persistent(root, cache, cache_dir):
    state = cache.state()
    if state["blocked"]:
        return CatalogLoadResult(None, "unavailable", "trust_state_blocked")
    try:
        manifest, raw = _manifest(root)
        accepted = _accepted(state, manifest, raw)
    except CatalogError as error:
        return _recover(cache, cache_dir, state, str(error))
    accepted = _persist_acceptance(cache, state, accepted)
    if not _allowed(manifest, accepted):
        return _recover(cache, cache_dir, accepted, "database_withdrawn")
    catalog = None
    try:
        digest = manifest["db"]["sha256"]
        manifest_digest = _sha(raw)
        data = cache.blob("database", digest)
        unchanged = (state["manifest_sha256"] == manifest_digest
                     and manifest_digest in state["active"] and data is not None)
        # A local immutable descriptor provides conditional equivalence.
        # Reuse only exact cached bytes; if missing/corrupt, make one bounded
        # unconditional file read, not an invented 304/hit.
        if data is None:
            data = _db_source(root, manifest)
        catalog = KnowledgeCatalog.from_bytes(raw, data, authorize=_authorizer(cache_dir, accepted, manifest))
        cache.save_blob("manifest", raw)
        cache.save_blob("database", data)
        history = [manifest_digest, *(d for d in accepted["active"] if d != manifest_digest)][:2]
        next_state = {**accepted, "active": history}
        if next_state != accepted:
            cache.save_state(next_state)
        return CatalogLoadResult(catalog, "not_modified" if unchanged else "activated")
    except (CatalogError, OSError) as error:
        if catalog is not None:
            catalog.close()
        return _recover(cache, cache_dir, accepted, str(error) if isinstance(error, CatalogError) else "cache_write_failed")


def _load_ephemeral(root, cache_dir):
    initial = _read_trust(cache_dir) if cache_dir is not None else _empty()
    manifest, raw = _manifest(root)
    accepted = _accepted(initial, manifest, raw)
    require(_allowed(manifest, accepted), "database_withdrawn")
    data = _db_source(root, manifest)
    catalog = KnowledgeCatalog.from_bytes(raw, data,
        authorize=_ephemeral_authorizer(cache_dir, initial, accepted, manifest))
    return CatalogLoadResult(catalog, "activated", "no_cache_ephemeral" if _no_cache() else "ephemeral")


def load_local_preview(db_path: Path, *, cache_dir: Path | None = None) -> CatalogLoadResult:
    """Load only an explicitly selected food.db and adjacent manifest.

    No cache is written by default. TABETAI_NO_CACHE reads solely the
    existing trust ledger if an explicit cache directory was supplied; no
    artifact/result bytes or new trust state are written. A preview grant
    never applies to the separately packaged catalog.
    """
    try:
        path = Path(db_path).absolute()
        require(path.name == DB_FILENAME, "preview_requires_food_db")
        root = path.parent
        # Even if a cache might contain the artifact, the explicit preview
        # name must not be a link to a different file.
        if path.is_symlink():
            raise CatalogError("unsafe_preview_path")
        if cache_dir is None or _no_cache():
            return _load_ephemeral(root, cache_dir)
        cache_dir = Path(cache_dir).absolute()
        # Never use the release directory as the writable cache namespace.
        require(cache_dir != root and root not in cache_dir.parents, "cache_inside_release")
        with _scope(cache_dir, create=True, lock=True) as cache:
            return _load_persistent(root, cache, cache_dir)
    except (CatalogError, OSError, TypeError, ValueError, RecursionError, OverflowError) as error:
        return CatalogLoadResult(None, "unavailable", str(error) if isinstance(error, CatalogError) else "cache_unavailable")
