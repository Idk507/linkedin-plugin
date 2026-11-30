"""Serialize changes to the stored credential across local processes.

The OS credential store has no compare-and-delete, so every writer in this
package takes one per-user file lock. Programs that ignore it are not stopped.
"""

import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Iterator

from linkedin_mcp.config import DATA_DIR_NAME
from linkedin_mcp.errors import CredentialStoreError

if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


TIMEOUT_SECONDS = 10.0

_thread_lock = threading.RLock()
_depth = 0


def lock_path() -> Path:
    """One lock per OS user, like the credential, whatever the data folder setting."""
    return Path.home() / DATA_DIR_NAME / "credential.lock"


def _wait_for_lock(handle: IO[bytes]) -> None:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while True:
        try:
            _try_lock(handle)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise CredentialStoreError("Another sign-in operation is still running") from None
            time.sleep(0.05)


@contextmanager
def credential_lock() -> Iterator[None]:
    """Hold the credential lock; nested use in the same thread is allowed."""
    global _depth
    with _thread_lock:
        if _depth:
            yield
            return
        try:
            path = lock_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = path.open("a+b")
        except (OSError, RuntimeError):
            raise CredentialStoreError("The credential lock file cannot be opened") from None
        with handle:
            _wait_for_lock(handle)
            _depth += 1
            try:
                yield
            finally:
                _depth -= 1
                _unlock(handle)
