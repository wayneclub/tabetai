"""Explicit local-canary market release loading; no network or implicit cache."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

try:
    import fcntl
except ImportError:  # persistent activation requires a working process lock
    fcntl = None

from tabetai.application.food.market_release import (
    MAX_ARTIFACT_BYTES, MAX_CACHE_BYTES, MAX_MANIFEST_BYTES, PILOT_MARKETS,
    PackPair, canonical_bytes, compose_pair, parse_manifest,
)

MANIFEST_KEY = "manifest.json"
_STATE_MAX = 512 * 1024
_LOCK_WAIT_S = 10
_MAX_DIRECTORY_ENTRIES = 4096
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_OBJECT_KEY = re.compile(r"objects/([0-9a-f]{64})\.json\Z")
_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
_DIR_FLAGS = _FLAGS | getattr(os, "O_DIRECTORY", 0)


@dataclass(frozen=True)
class ReadResult:
    status: int
    body: bytes | None = None
    etag: str | None = None


@dataclass(frozen=True)
class LoadResult:
    pair: PackPair | None
    status: str
    reason: str | None = None


class _Failure(ValueError):
    pass


def _digest(raw):
    return sha256(raw).hexdigest()


def _hash(value):
    return type(value) is str and _HEX.fullmatch(value) is not None


def _etag(value, digest):
    return value if type(value) is str and value == '"' + digest + '"' else None


def _private(info):
    return not info.st_mode & 0o077 and info.st_uid == os.getuid()


@contextmanager
def _directory(path, *, parent=None, private=False):
    fd = os.open(path, _DIR_FLAGS, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or (private and not _private(info)):
            raise _Failure("unsafe_directory")
        yield fd
    finally:
        os.close(fd)


def _read_file(parent, name, limit, *, private=False):
    try:
        fd = os.open(name, _FLAGS, dir_fd=parent)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or (private and not _private(info)):
            raise _Failure("unsafe_file")
        if not 0 < info.st_size <= limit:
            raise _Failure("file_bounds")
        raw = handle.read(limit + 1)
        if len(raw) != info.st_size or len(raw) > limit:
            raise _Failure("file_bounds")
        return raw


def local_reader(directory):
    """Read only exact canary manifest/object keys from one explicit directory."""
    root = Path(directory)

    def read(key, if_none_match=None):
        match = _OBJECT_KEY.fullmatch(key) if type(key) is str else None
        if key != MANIFEST_KEY and match is None:
            return ReadResult(400)
        try:
            with _directory(root) as parent:
                if key == MANIFEST_KEY:
                    raw = _read_file(parent, MANIFEST_KEY, MAX_MANIFEST_BYTES)
                else:
                    with _directory("objects", parent=parent) as objects:
                        raw = _read_file(objects, match[1] + ".json", MAX_ARTIFACT_BYTES)
        except FileNotFoundError:
            return ReadResult(404)
        except _Failure as error:
            return ReadResult(413 if str(error) == "file_bounds" else 400)
        except (OSError, ValueError):
            return ReadResult(400)
        if raw is None:
            return ReadResult(404)
        etag = '"' + _digest(raw) + '"'
        if key == MANIFEST_KEY and if_none_match == etag:
            return ReadResult(304, etag=etag)
        return ReadResult(200, raw, etag)

    return read


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _Failure("trust_state_corrupt")
        result[key] = value
    return result


def _empty_state():
    return {"schema_version": 1, "sequence": 0, "manifest_sha256": None, "etag": None,
            "withdrawals": [], "active": {}, "blocked": False}


def _parse_state(raw):
    try:
        state = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if type(state) is not dict or set(state) != set(_empty_state()) or canonical_bytes(state) != raw:
            raise _Failure("trust_state_corrupt")
        if (type(state["schema_version"]) is not int or state["schema_version"] != 1
                or type(state["sequence"]) is not int or not 0 < state["sequence"] <= 2**53-1
                or not _hash(state["manifest_sha256"]) or type(state["blocked"]) is not bool
                or (state["etag"] is not None and _etag(state["etag"], state["manifest_sha256"]) is None)):
            raise _Failure("trust_state_corrupt")
        denies, active = state["withdrawals"], state["active"]
        if (type(denies) is not list or not all(_hash(item) for item in denies)
                or sorted(set(denies)) != denies or type(active) is not dict):
            raise _Failure("trust_state_corrupt")
        for market, entries in active.items():
            if (market not in PILOT_MARKETS or type(entries) is not list or not 1 <= len(entries) <= 2
                    or not all(_hash(item) for item in entries) or len(set(entries)) != len(entries)):
                raise _Failure("trust_state_corrupt")
        return state
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError) as error:
        raise _Failure("trust_state_corrupt") from error


@contextmanager
def _lock(root):
    if fcntl is None:
        raise _Failure("cache_lock_unavailable")
    fd = os.open("release.lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) |
                 getattr(os, "O_NONBLOCK", 0), 0o600, dir_fd=root)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not _private(info):
            raise _Failure("unsafe_cache_lock")
        deadline = time.monotonic() + _LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise _Failure("cache_lock_timeout") from None
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def _atomic(parent, name, raw):
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or not _private(info):
            raise _Failure("unsafe_cache_file")
    except FileNotFoundError:
        pass
    temp = ".stage-" + secrets.token_hex(12)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    finally:
        # Only the temporary file created by this write is ever removed.
        try:
            os.unlink(temp, dir_fd=parent)
        except FileNotFoundError:
            pass


def _folder_size(fd):
    size = 0
    with os.scandir(fd) as entries:
        for index, entry in enumerate(entries):
            if index >= _MAX_DIRECTORY_ENTRIES:
                raise _Failure("cache_capacity")
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                size += info.st_size
    return size


class _Cache:
    def __init__(self, root):
        self.root = root

    def read_state(self):
        try:
            raw = _read_file(self.root, "state.json", _STATE_MAX, private=True)
            if raw is not None:
                return _parse_state(raw)
            # A missing ledger alongside a prior initialization marker or
            # persisted artifacts is not a fresh cache. The marker is written
            # before first acceptance, including withdrawal-only manifests.
            if _read_file(self.root, "trust.initialized", 64, private=True) is not None:
                raise _Failure("trust_state_missing")
            for folder in ("manifests", "objects"):
                try:
                    with _directory(folder, parent=self.root, private=True) as child:
                        with os.scandir(child) as entries:
                            if next(entries, None) is not None:
                                raise _Failure("trust_state_missing")
                except FileNotFoundError:
                    pass
            return _empty_state()
        except (OSError, ValueError, OverflowError, RecursionError) as error:
            if isinstance(error, _Failure) and str(error) == "trust_state_missing":
                raise
            raise _Failure("trust_state_corrupt") from error

    def size(self):
        size = _folder_size(self.root)
        for folder in ("manifests", "objects"):
            try:
                with _directory(folder, parent=self.root, private=True) as child:
                    size += _folder_size(child)
            except FileNotFoundError:
                pass
        return size

    def write_state(self, state):
        raw = canonical_bytes(state)
        marker = b"food-market-release-v1\n"
        initial = _read_file(self.root, "trust.initialized", 64, private=True) is None
        extra = len(marker) if initial else 0
        if len(raw) > _STATE_MAX or self.size() + len(raw) + extra > MAX_CACHE_BYTES:
            raise _Failure("trust_state_capacity")
        if initial:
            _atomic(self.root, "trust.initialized", marker)
        _atomic(self.root, "state.json", raw)

    def read_blob(self, folder, digest, limit):
        if not _hash(digest):
            return None
        try:
            with _directory(folder, parent=self.root, private=True) as child:
                raw = _read_file(child, digest + ".json", limit, private=True)
            return raw if raw is not None and _digest(raw) == digest else None
        except (OSError, ValueError):
            return None

    def write_blob(self, folder, raw, limit):
        digest = _digest(raw)
        if self.read_blob(folder, digest, limit) == raw:
            return
        # Reserve room for a new atomic copy of the trust ledger regardless
        # of artifact churn. No broad cleanup or eviction of foreign files.
        if not 0 < len(raw) <= limit or self.size() + len(raw) > MAX_CACHE_BYTES - _STATE_MAX:
            raise _Failure("cache_capacity")
        try:
            os.mkdir(folder, mode=0o700, dir_fd=self.root)
        except FileExistsError:
            pass
        with _directory(folder, parent=self.root, private=True) as child:
            _atomic(child, digest + ".json", raw)


def _ask(read, key, conditional):
    try:
        result = read(key, conditional)
        if not isinstance(result, ReadResult) or type(result.status) is not int:
            raise _Failure("invalid_read_result")
        return result
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        if isinstance(error, _Failure):
            raise
        raise _Failure("source_unavailable") from error


def _stored_manifest(cache, digest):
    if cache is None or not _hash(digest):
        return None
    raw = cache.read_blob("manifests", digest, MAX_MANIFEST_BYTES)
    if raw is not None:
        try:
            return parse_manifest(raw), raw
        except (ValueError, TypeError, RecursionError):
            pass
    return None


def _manifest(read, cache, state):
    previous = _stored_manifest(cache, state["manifest_sha256"]) if state["etag"] else None
    if previous is not None and previous[0]["sequence"] != state["sequence"]:
        raise _Failure("trust_state_corrupt")
    conditional = state["etag"] if previous is not None else None
    response = _ask(read, MANIFEST_KEY, conditional)
    if response.status == 304:
        if previous is not None and response.body in (None, b"") and response.etag in (None, conditional):
            return previous[0], previous[1], conditional, "not_modified"
        # One bounded unconditional retry if the 304 cannot prove any bytes.
        response = _ask(read, MANIFEST_KEY, None)
    if response.status != 200 or type(response.body) is not bytes or not 0 < len(response.body) <= MAX_MANIFEST_BYTES:
        raise _Failure("manifest_unavailable")
    try:
        manifest = parse_manifest(response.body)
    except (ValueError, TypeError, RecursionError) as error:
        raise _Failure("invalid_manifest") from error
    return manifest, response.body, _etag(response.etag, _digest(response.body)), "activated"


def _accepted_state(state, manifest, raw, etag):
    sequence, digest = manifest["sequence"], _digest(raw)
    if sequence < state["sequence"]:
        raise _Failure("sequence_replay")
    if sequence == state["sequence"] and digest != state["manifest_sha256"]:
        raise _Failure("same_sequence_conflict")
    denies = sorted(set(state["withdrawals"]) | set(manifest["withdrawals"]))
    accepted = {**state, "sequence": sequence, "manifest_sha256": digest, "etag": etag,
                "withdrawals": denies}
    return accepted


def _descriptors(manifest, market, denies):
    descriptor = manifest["markets"].get(market)
    if descriptor is None:
        raise _Failure("market_absent")
    core = manifest["global"]
    if core["sha256"] in denies or descriptor["sha256"] in denies:
        raise _Failure("artifact_withdrawn")
    return core, descriptor


def _verified_body(raw, descriptor):
    return type(raw) is bytes and len(raw) == descriptor["size"] and _digest(raw) == descriptor["sha256"]


def _object(cache, descriptor, read):
    raw = cache.read_blob("objects", descriptor["sha256"], MAX_ARTIFACT_BYTES) if cache is not None else None
    if _verified_body(raw, descriptor):
        return raw
    response = _ask(read, descriptor["key"], None)
    if response.status != 200 or not _verified_body(response.body, descriptor):
        raise _Failure("artifact_unavailable")
    return response.body


def _compose(manifest, market, core, overlay):
    try:
        return compose_pair(manifest, market, core, overlay)
    except (ValueError, TypeError, RecursionError) as error:
        raise _Failure("invalid_pair") from error


def _recover(cache, market, state, reason):
    if cache is None or state["blocked"] or reason in ("trust_state_corrupt", "trust_state_missing"):
        return LoadResult(None, "unavailable", reason)
    for digest in state["active"].get(market, []):
        stored = _stored_manifest(cache, digest)
        if stored is None:
            continue
        manifest, raw = stored
        if manifest["sequence"] > state["sequence"] or (
                manifest["sequence"] == state["sequence"] and digest != state["manifest_sha256"]):
            continue
        try:
            core, overlay = _descriptors(manifest, market, set(state["withdrawals"]) | set(manifest["withdrawals"]))
            core_raw = cache.read_blob("objects", core["sha256"], MAX_ARTIFACT_BYTES)
            overlay_raw = cache.read_blob("objects", overlay["sha256"], MAX_ARTIFACT_BYTES)
            if _verified_body(core_raw, core) and _verified_body(overlay_raw, overlay):
                return LoadResult(_compose(manifest, market, core_raw, overlay_raw), "fallback", reason)
        except _Failure:
            continue
    return LoadResult(None, "unavailable", reason)


def _without_revoked_pointers(cache, accepted):
    denies = set(accepted["withdrawals"])
    if cache is None or not denies:
        return accepted
    allowed = {}
    for market, entries in accepted["active"].items():
        for digest in entries:
            stored = _stored_manifest(cache, digest)
            if stored is not None:
                try:
                    _descriptors(stored[0], market, denies | set(stored[0]["withdrawals"]))
                    allowed.setdefault(market, []).append(digest)
                except _Failure:
                    pass
    return {**accepted, "active": allowed}


def _persist_acceptance(cache, old, accepted):
    if cache is None or accepted == old:
        return
    if len(canonical_bytes(accepted)) > _STATE_MAX:
        # A bounded trust ledger cannot forget known denies. Persist a fail-
        # closed marker instead of truncating the union and allowing replay.
        blocked = {**old, "sequence": accepted["sequence"], "manifest_sha256": accepted["manifest_sha256"],
                   "etag": None, "active": {}, "blocked": True}
        cache.write_state(blocked)
        raise _Failure("trust_state_capacity")
    cache.write_state(accepted)


def _load(market, read, cache, state, *, ephemeral_reason=None):
    if state["blocked"]:
        return LoadResult(None, "unavailable", "trust_state_capacity")
    try:
        manifest, raw, etag, status = _manifest(read, cache, state)
        accepted = _accepted_state(state, manifest, raw, etag)
        if accepted["withdrawals"] != state["withdrawals"]:
            accepted = _without_revoked_pointers(cache, accepted)
    except _Failure as error:
        return _recover(cache, market, state, str(error))
    # Persist high-water and withdrawals before downloading either artifact.
    # Failure to record this trust transition cannot safely serve a prior pair.
    try:
        _persist_acceptance(cache, state, accepted)
    except (OSError, ValueError, OverflowError):
        return LoadResult(None, "unavailable", "trust_state_write_failed")
    try:
        core, overlay = _descriptors(manifest, market, set(accepted["withdrawals"]))
        core_raw, overlay_raw = _object(cache, core, read), _object(cache, overlay, read)
        pair = _compose(manifest, market, core_raw, overlay_raw)
        if cache is not None:
            cache.write_blob("manifests", raw, MAX_MANIFEST_BYTES)
            cache.write_blob("objects", core_raw, MAX_ARTIFACT_BYTES)
            cache.write_blob("objects", overlay_raw, MAX_ARTIFACT_BYTES)
            digest = accepted["manifest_sha256"]
            history = [digest, *(item for item in accepted["active"].get(market, []) if item != digest)][:2]
            active = {**accepted, "active": {**accepted["active"], market: history}}
            if active != accepted:
                cache.write_state(active)
        return LoadResult(pair, status, ephemeral_reason)
    except _Failure as error:
        return _recover(cache, market, accepted, str(error))
    except (OSError, ValueError, OverflowError):
        return _recover(cache, market, accepted, "cache_write_failed")


def _read_only_state(path):
    try:
        with _directory(path, private=True) as root:
            return _Cache(root).read_state()
    except FileNotFoundError:
        return _empty_state()


def _without_cache(market, read, path):
    state = _read_only_state(path)
    result = _load(market, read, None, state, ephemeral_reason="no_cache_ephemeral")
    if result.pair is not None:
        # A concurrent persistent reader may have observed a withdrawal or
        # advanced high-water while this invocation downloaded its own bytes.
        # Re-read only the trust ledger, never cached artifacts.
        latest = _read_only_state(path)
        pair = result.pair
        if (latest["blocked"] or latest["sequence"] > pair.sequence
                or (latest["sequence"] == pair.sequence and latest["manifest_sha256"] != pair.manifest_sha256)
                or pair.core_sha256 in latest["withdrawals"] or pair.market_sha256 in latest["withdrawals"]):
            return LoadResult(None, "unavailable", "trust_state_changed")
        if latest["sequence"] < state["sequence"]:
            return LoadResult(None, "unavailable", "trust_state_changed")
    return result


def load_market_release(market, read, *, cache_dir: Path | None = None):
    """Pin one verified pair or a visibly degraded result for one destination.

    With no explicit directory the invocation is entirely ephemeral. With an
    explicit directory and TABETAI_NO_CACHE=1, only the trust ledger is read;
    new withdrawals can be honored this call but cannot be persisted.
    """
    if market not in PILOT_MARKETS:
        return LoadResult(None, "unsupported", "unsupported_market")
    if cache_dir is None:
        return _load(market, read, None, _empty_state(), ephemeral_reason="ephemeral")
    path = Path(cache_dir)
    try:
        if os.environ.get("TABETAI_NO_CACHE") == "1":
            return _without_cache(market, read, path)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _directory(path, private=True) as root, _lock(root):
            cache = _Cache(root)
            return _load(market, read, cache, cache.read_state())
    except _Failure as error:
        return LoadResult(None, "unavailable", str(error))
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        return LoadResult(None, "unavailable", "cache_unavailable")
