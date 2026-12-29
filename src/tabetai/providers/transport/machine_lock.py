"""A lock that every Tabetai process on this machine shares, for spacing requests to one host."""

from contextlib import contextmanager
import os

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None


@contextmanager
def machine_lock(path):
    """Hold the lock file. Without a writable cache the caller goes on alone: spacing is no reason to fail a read."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handle = open(path, "a+")
    except OSError:
        yield
        return
    with handle:  # closing the file releases the lock
        if fcntl is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            except OSError:
                pass  # some network drives have no locks
        yield
