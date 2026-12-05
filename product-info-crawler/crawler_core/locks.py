from __future__ import annotations

import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterator


class LockUnavailableError(RuntimeError):
    """Raised when another process/thread holds an advisory file lock."""


def _try_lock(handle: BinaryIO) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle: BinaryIO) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def advisory_file_lock(path: Path, *, timeout_sec: float = 0) -> Iterator[None]:
    """Hold a non-blocking cross-process lock for the context lifetime.

    The small lock file intentionally remains on disk. Its *OS lock*, not file
    existence, represents ownership, so a crash or forced process exit releases
    ownership automatically and cannot permanently block later runs.
    """

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        deadline = time.monotonic() + max(0.0, float(timeout_sec))
        while True:
            try:
                _try_lock(handle)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise LockUnavailableError(str(path)) from exc
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        try:
            yield
        finally:
            try:
                _unlock(handle)
            except OSError:
                # Closing the handle releases the OS lock even if explicit
                # unlock fails during interpreter/process teardown.
                pass
    finally:
        handle.close()
