"""Transactional replacement of the authoring compiler's *fixed* derived assets.

The explicit writer locks a selected, owner-controlled POSIX checkout.  Every
path inside it is opened relative to a trusted directory descriptor.  This is
an advisory lock for cooperating writers, not a filesystem-wide transaction:
a crash between different generated files can leave an incomplete projection.
The compiler's read-only --check detects that state; an explicit sync repairs
it.  Ordinary exceptions restore the original bytes and permission bits.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import sha256
import logging
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import stat
import time
from typing import Callable

try:
    import fcntl
except ImportError:  # Authoring writes require supported no-follow POSIX I/O.
    fcntl = None


ASSET_PATHS = (
    "docs/development/food-id-map.json",
    "integrations/muse/FOOD-KNOWLEDGE.md",
    "integrations/muse/FOOD-TOPOLOGY.json",
    "integrations/muse/FOOD-TOPOLOGY.md",
    "src/tabetai/knowledge/categories.json",
    "src/tabetai/knowledge/category_names.json",
    "src/tabetai/knowledge/food-v2.json",
    "src/tabetai/knowledge/food_names.json",
    "src/tabetai/knowledge/regional-profiles.json",
)
_PATH_SET = frozenset(ASSET_PATHS)
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_MAX_ASSET_BYTES = 16 * 1024 * 1024
_MAX_PLAN_BYTES = 64 * 1024 * 1024
_LOCK_WAIT_S = 10
_MISSING_MODE = 0o644


class AssetTransactionError(ValueError):
    """A generated-asset write was refused or could not finish safely."""


@dataclass(frozen=True)
class _File:
    body: bytes
    mode: int
    identity: tuple
    version: tuple

    @property
    def digest(self):
        return sha256(self.body).hexdigest()


@dataclass
class _Stage:
    name: str
    identity: tuple
    mode: int
    body: bytes


@dataclass
class _Entry:
    path: str
    parent: int
    name: str
    original: _File | None
    planned: bytes
    staged: _Stage | None = None
    backup: _Stage | None = None


def _require_supported():
    if fcntl is None or not all(hasattr(os, attr) for attr in ("O_NOFOLLOW", "O_DIRECTORY", "getuid")):
        raise AssetTransactionError("Safe generated-asset transaction is unavailable on this platform")


def _identity(info):
    return (info.st_dev, info.st_ino)


def _version(info):
    return (_identity(info), info.st_mode, info.st_uid, info.st_gid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _directory_flags():
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _safe_directory(info, dev):
    return (stat.S_ISDIR(info.st_mode) and info.st_dev == dev
            and info.st_uid == os.getuid() and not info.st_mode & 0o022)


def _safe_file(info, dev):
    return (stat.S_ISREG(info.st_mode) and info.st_dev == dev
            and info.st_uid == os.getuid() and info.st_nlink == 1
            and not info.st_mode & 0o7000)


@contextmanager
def _checkout(checkout):
    _require_supported()
    path = Path(checkout).absolute()
    # Deliberately do not resolve internal symlinks. System aliases of the
    # chosen root's ancestors (e.g. /tmp on macOS) do not select child paths.
    fd = os.open(path, _directory_flags())
    try:
        info = os.fstat(fd)
        if not _safe_directory(info, info.st_dev) or _identity(os.stat(path, follow_symlinks=False)) != _identity(info):
            raise AssetTransactionError("Unsafe checkout directory")
        yield path, fd, info.st_dev
    finally:
        os.close(fd)


@contextmanager
def _lock(fd):
    # Lock the owner-controlled checkout inode rather than creating a
    # persistent lock file that could become an untracked or split lock.
    deadline = time.monotonic() + _LOCK_WAIT_S
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise AssetTransactionError("Generated-asset writer lock timed out") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _parent_parts(path):
    # Only call with one of the literal allowlisted paths, not caller input.
    return PurePosixPath(path).parts[:-1]


def _open_parent(root, parts, dev):
    fd = os.dup(root)
    try:
        for part in parts:
            new = os.open(part, _directory_flags(), dir_fd=fd)
            os.close(fd)
            fd = new
            if not _safe_directory(os.fstat(fd), dev):
                raise AssetTransactionError("Unsafe generated-asset parent")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _assert_checkout(path, root, dev):
    info = os.stat(path, follow_symlinks=False)
    if not _safe_directory(info, dev) or _identity(info) != _identity(os.fstat(root)):
        raise AssetTransactionError("Selected checkout changed during transaction")


def _assert_parent(root, entry, dev):
    fd = _open_parent(root, _parent_parts(entry.path), dev)
    try:
        if _identity(os.fstat(fd)) != _identity(os.fstat(entry.parent)):
            raise AssetTransactionError("Generated-asset parent changed: " + entry.path)
    finally:
        os.close(fd)


def _read(parent, name, dev):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                     dir_fd=parent)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not _safe_file(before, dev) or not 0 <= before.st_size <= _MAX_ASSET_BYTES:
            raise AssetTransactionError("Unsafe generated file: " + name)
        body = handle.read(_MAX_ASSET_BYTES + 1)
        after = os.fstat(handle.fileno())
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (len(body) != before.st_size or len(body) > _MAX_ASSET_BYTES
                or _version(before) != _version(after) or _version(current) != _version(after)):
            raise AssetTransactionError("Generated file changed while reading: " + name)
    return _File(body, stat.S_IMODE(before.st_mode), _identity(before), _version(before))


def _digest(file):
    return file.digest if file is not None else None


def _same_original(file, original):
    if file is None or original is None:
        return file is original
    return file.version == original.version and file.body == original.body


def _same_stage(file, stage, *, installed=False, incomplete=False):
    if file is None or stage is None:
        return False
    modes = {stage.mode, 0o600} if incomplete else {stage.mode if installed else 0o600}
    return file.identity == stage.identity and file.mode in modes and file.body == stage.body


def _entries(root, dev, stack, planned=None):
    parents = {}
    result = []
    for path in ASSET_PATHS:
        parts = _parent_parts(path)
        if parts not in parents:
            fd = _open_parent(root, parts, dev)
            stack.callback(os.close, fd)
            parents[parts] = fd
        parent = parents[parts]
        name = PurePosixPath(path).name
        result.append(_Entry(path, parent, name, _read(parent, name, dev),
                             planned[path] if planned is not None else b""))
    return result


def snapshot_assets(checkout: Path) -> dict[str, str | None]:
    """Read a precompile fence; missing files are explicit, never inferred."""
    try:
        with _checkout(checkout) as (path, root, dev), ExitStack() as stack:
            entries = _entries(root, dev, stack)
            _assert_checkout(path, root, dev)
            for entry in entries:
                _assert_parent(root, entry, dev)
            return {entry.path: _digest(entry.original) for entry in entries}
    except OSError as error:
        raise AssetTransactionError("Unable to snapshot safe generated assets") from error


def _valid_digest(value):
    return type(value) is str and _HASH.fullmatch(value) is not None


def _validate_plan(planned, expected_outputs, expected_input_digest, input_digest):
    if type(planned) is not dict or set(planned) != _PATH_SET:
        raise AssetTransactionError("Generated-asset plan must contain exactly the allowed paths")
    if any(type(raw) is not bytes or not 0 < len(raw) <= _MAX_ASSET_BYTES for raw in planned.values()):
        raise AssetTransactionError("Invalid generated-asset byte payload")
    if sum(map(len, planned.values())) > _MAX_PLAN_BYTES:
        raise AssetTransactionError("Generated-asset plan exceeds byte limit")
    if (type(expected_outputs) is not dict or set(expected_outputs) != _PATH_SET
            or any(value is not None and not _valid_digest(value) for value in expected_outputs.values())):
        raise AssetTransactionError("Invalid generated-asset output fence")
    if not _valid_digest(expected_input_digest) or not callable(input_digest):
        raise AssetTransactionError("Missing authoring input fence")


def _check_inputs(path, expected, get_digest):
    if get_digest(path) != expected:
        raise AssetTransactionError("Authoring inputs changed; recompile before writing")


def _check_outputs(root, entries, dev, attempted=()):
    attempted = set(attempted)
    for entry in entries:
        _assert_parent(root, entry, dev)
        now = _read(entry.parent, entry.name, dev)
        if entry.path in attempted:
            if not _same_stage(now, entry.staged, installed=True):
                raise AssetTransactionError("Installed generated asset changed: " + entry.path)
        elif not _same_original(now, entry.original):
            raise AssetTransactionError("Generated asset changed; recompile before writing: " + entry.path)


def _owned_unlink(parent, stage):
    # Never remove a replaced name or a linked, foreign or unsafe file.
    if stage is None:
        return
    try:
        info = os.stat(stage.name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not _safe_file(info, stage.identity[0]) or _identity(info) != stage.identity:
        raise AssetTransactionError("Staging file identity changed; left untouched")
    os.unlink(stage.name, dir_fd=parent)


def _stage(parent, body, mode, dev):
    name = ".food-assets-stage-" + secrets.token_hex(16)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=parent)
    stage = _Stage(name, _identity(os.fstat(fd)), mode, body)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            # Keep the staged bytes owner-private, including backups; set
            # the original output mode only after atomic installation.
            os.fchmod(handle.fileno(), 0o600)
            os.fsync(handle.fileno())
            info = os.fstat(handle.fileno())
            if not _safe_file(info, dev) or _identity(info) != stage.identity or info.st_size != len(body):
                raise AssetTransactionError("Unsafe staged generated file")
        now = _read(parent, name, dev)
        if not _same_stage(now, stage):
            raise AssetTransactionError("Staged generated file changed")
        return stage
    except BaseException:
        _owned_unlink(parent, stage)
        raise


def _replace(parent, stage, name):
    os.replace(stage.name, name, src_dir_fd=parent, dst_dir_fd=parent)


def _set_mode(parent, name, stage, dev):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=parent)
    try:
        info = os.fstat(fd)
        if (not _safe_file(info, dev) or _identity(info) != stage.identity
                or _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != stage.identity):
            raise AssetTransactionError("Installed generated file identity changed")
        os.fchmod(fd, stage.mode)
        os.fsync(fd)
    finally:
        os.close(fd)


def _install(entry, dev):
    if not _same_stage(_read(entry.parent, entry.staged.name, dev), entry.staged):
        raise AssetTransactionError("Staged generated asset changed: " + entry.path)
    if entry.original is None:
        # Publish a missing path without replacing a file that appeared in
        # the meantime. The temporary second link is to OUR staged inode.
        os.link(entry.staged.name, entry.name, src_dir_fd=entry.parent,
                dst_dir_fd=entry.parent, follow_symlinks=False)
        os.unlink(entry.staged.name, dir_fd=entry.parent)
    else:
        _replace(entry.parent, entry.staged, entry.name)
    _set_mode(entry.parent, entry.name, entry.staged, dev)
    os.fsync(entry.parent)


def _rollback(entry, root, dev):
    _assert_parent(root, entry, dev)
    # If linking a new output succeeded but unlinking its temporary name
    # failed, those two links still refer only to our verified staged inode.
    # Remove just the new output before regular one-link verification.
    if entry.original is None and entry.staged is not None:
        try:
            target = os.stat(entry.name, dir_fd=entry.parent, follow_symlinks=False)
            temp = os.stat(entry.staged.name, dir_fd=entry.parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if (stat.S_ISREG(target.st_mode) and stat.S_ISREG(temp.st_mode)
                    and target.st_uid == temp.st_uid == os.getuid()
                    and target.st_nlink == temp.st_nlink == 2
                    and _identity(target) == _identity(temp) == entry.staged.identity
                    and stat.S_IMODE(target.st_mode) == 0o600):
                fd = os.open(entry.name, os.O_RDONLY | os.O_NOFOLLOW |
                             getattr(os, "O_NONBLOCK", 0), dir_fd=entry.parent)
                with os.fdopen(fd, "rb") as handle:
                    before = os.fstat(handle.fileno())
                    body = handle.read(_MAX_ASSET_BYTES + 1)
                    after = os.fstat(handle.fileno())
                current_target = os.stat(entry.name, dir_fd=entry.parent, follow_symlinks=False)
                current_temp = os.stat(entry.staged.name, dir_fd=entry.parent, follow_symlinks=False)
                if (body != entry.staged.body or _version(before) != _version(after)
                        or _version(before) != _version(target)
                        or _version(after) != _version(current_target)
                        or _version(after) != _version(current_temp)):
                    raise AssetTransactionError("Rollback refused for externally changed asset: " + entry.path)
                os.unlink(entry.name, dir_fd=entry.parent)
                os.fsync(entry.parent)
                return
    current = _read(entry.parent, entry.name, dev)
    if _same_original(current, entry.original):
        return  # The failing operation did not replace this file.
    if not _same_stage(current, entry.staged, incomplete=True):
        # A noncooperating editor changed an output after installation. Do
        # not overwrite or remove somebody else's replacement.
        raise AssetTransactionError("Rollback refused for externally changed asset: " + entry.path)
    if entry.original is None:
        os.unlink(entry.name, dir_fd=entry.parent)
    else:
        if not _same_stage(_read(entry.parent, entry.backup.name, dev), entry.backup):
            raise AssetTransactionError("Rollback backup changed: " + entry.path)
        _replace(entry.parent, entry.backup, entry.name)
        _set_mode(entry.parent, entry.name, entry.backup, dev)
    os.fsync(entry.parent)
    again = _read(entry.parent, entry.name, dev)
    if entry.original is None:
        if again is not None:
            raise AssetTransactionError("Rollback failed: " + entry.path)
    elif again is None or again.body != entry.original.body or again.mode != entry.original.mode:
        raise AssetTransactionError("Rollback failed: " + entry.path)


def _cleanup(entries):
    failures = []
    for entry in entries:
        for stage in (entry.staged, entry.backup):
            try:
                _owned_unlink(entry.parent, stage)
            except (OSError, AssetTransactionError):
                failures.append(entry.path)
    return sorted(set(failures))


def write_assets(checkout: Path, planned: dict[str, bytes], *,
                 expected_input_digest: str, input_digest: Callable[[Path], str],
                 expected_outputs: dict[str, str | None]) -> tuple[str, ...]:
    """Replace all changed compiler projections, or restore the prior set.

    The caller must capture the authoritative input digest and the output
    snapshot *before* compilation. This function never triggers compilation
    or reads alternative authoring paths. It rechecks both fences under the
    lock and after staging. Unexpected or missing parent directories are
    not created. An unchanged plan opens no staging files.
    """
    _validate_plan(planned, expected_outputs, expected_input_digest, input_digest)
    try:
        with _checkout(checkout) as (path, root, dev), _lock(root), ExitStack() as stack:
            _check_inputs(path, expected_input_digest, input_digest)
            entries = _entries(root, dev, stack, planned)
            for entry in entries:
                if _digest(entry.original) != expected_outputs[entry.path]:
                    raise AssetTransactionError("Generated asset changed; recompile before writing: " + entry.path)
            changed = [entry for entry in entries
                       if entry.original is None or entry.original.body != entry.planned]
            if not changed:
                _assert_checkout(path, root, dev)
                _check_outputs(root, entries, dev)
                _check_inputs(path, expected_input_digest, input_digest)
                return ()

            attempted = []
            try:
                for entry in changed:
                    _assert_parent(root, entry, dev)
                    mode = entry.original.mode if entry.original is not None else _MISSING_MODE
                    entry.staged = _stage(entry.parent, entry.planned, mode, dev)
                    if entry.original is not None:
                        entry.backup = _stage(entry.parent, entry.original.body, mode, dev)
                    os.fsync(entry.parent)
                _assert_checkout(path, root, dev)
                _check_inputs(path, expected_input_digest, input_digest)
                _check_outputs(root, entries, dev)
                for entry in changed:
                    _assert_checkout(path, root, dev)
                    _check_outputs(root, entries, dev, (x.path for x in attempted))
                    attempted.append(entry)
                    _install(entry, dev)
                _check_inputs(path, expected_input_digest, input_digest)
                _assert_checkout(path, root, dev)
                _check_outputs(root, entries, dev, (x.path for x in attempted))
            except BaseException as error:
                failures = []
                for entry in reversed(attempted):
                    try:
                        _rollback(entry, root, dev)
                    except (OSError, AssetTransactionError):
                        failures.append(entry.path)
                if failures:
                    # Retain own backups when restoration was blocked, rather
                    # than destroy the only recovery bytes. --check must fail.
                    raise AssetTransactionError("Generated-asset rollback incomplete: "
                                                + ", ".join(sorted(set(failures)))) from error
                cleanup = _cleanup(changed)
                if cleanup:
                    raise AssetTransactionError("Generated-asset rollback restored bytes but could not "
                                                "clean staging: " + ", ".join(cleanup)) from error
                raise

            cleanup = _cleanup(changed)
            if cleanup:
                # The full byte set has already been verified and committed.
                # Do not describe a refused cleanup as a failed replacement
                # or attempt a rollback after backups may have been removed.
                logging.getLogger(__name__).warning(
                    "Generated assets replaced; staging cleanup refused: %s", ", ".join(cleanup))
            return tuple(entry.path for entry in changed)
    except OSError as error:
        raise AssetTransactionError("Failed generated-asset transaction") from error
