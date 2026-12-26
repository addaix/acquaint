"""One writer at a time, and never half a file: the lock and the write that the files of a record share.

A file that is read, changed and written back (the asks ledger, a digest, the recorded
identities) loses a row when two writers do it at once, and is seen half written by
whoever reads it meanwhile. :func:`ledger_lock` gives the first the right to change it,
and :func:`write_whole` puts the new text in place in one step.

>>> from acquaint.store import Store
>>> entity = Store(files={"people/ada/PROFILE.md": "---\\nname: Ada\\n---\\n"})["people/ada"]
>>> with ledger_lock(entity, "asks.yaml"):
...     write_whole(entity, "asks.yaml", "asks: []\\n")
>>> entity["asks.yaml"]
'asks: []\\n'
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from acquaint.store import AcquaintError, Entity

__all__ = ["DFLT_LOCK_TIMEOUT", "LockTimeout", "ledger_lock", "write_whole"]


class LockTimeout(AcquaintError):
    """Someone else kept the lock for as long as this writer waited."""


#: How long a writer waits for the file's lock (a write takes milliseconds).
DFLT_LOCK_TIMEOUT = 10.0
_process_locks: dict[tuple, threading.Lock] = {}
_process_locks_guard = threading.Lock()


@contextmanager
def ledger_lock(
    entity: Entity,
    file: str,
    *,
    timeout: float = DFLT_LOCK_TIMEOUT,
    stale: float | None = None,
) -> Iterator[None]:
    """Hold the exclusive right to change ``file`` (``asks.yaml``, ``log``, ``digests``) of ``entity``.

    On disk: an operating-system lock (``flock``, ``msvcrt.locking`` on Windows) on a
    hidden file beside the data (``.<file>.lock``), retried for ``timeout`` seconds. The
    system drops it when its holder ends, whatever the way, so no lock is ever stale and
    none is ever broken from under a live writer (``stale`` is ignored: kept so callers of
    the first version still work). In memory (a ``dict`` store): a process lock. Read,
    change and write the file inside it, or two writers can pick the same id or lose
    each other's row (see :func:`acquaint.asks.update_rows`). It is not re-entrant: a
    holder that takes it again waits for itself, then fails.
    """
    store = entity.store
    if store.root is None:
        with _process_locks_guard:
            lock = _process_locks.setdefault(
                (id(store.files), entity.key, file), threading.Lock()
            )
        if not lock.acquire(timeout=timeout):
            raise LockTimeout(
                f"{entity.key}/{file} is being written by someone else (waited {timeout:g}s)"
            )
        try:
            yield
        finally:
            lock.release()
        return
    path = store.root / entity.key / f".{file}.lock"
    fd = os.open(
        path, os.O_CREAT | os.O_RDWR
    )  # a persistent file: the lock is on it, not its existence
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _lock_fd(fd)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise LockTimeout(
                        f"{entity.key}/{file} is being written by someone else (waited {timeout:g}s)"
                    ) from None
                time.sleep(0.005)
        try:
            yield
        finally:
            _unlock_fd(fd)
    finally:
        os.close(fd)


def _lock_fd(fd: int) -> None:
    """Take the exclusive advisory lock on an open file, without blocking (``OSError`` when held)."""
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:  # Windows
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)


def _unlock_fd(fd: int) -> None:
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
    except ImportError:  # Windows
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def write_whole(entity: Entity, file: str, text: str) -> None:
    """Write a file whole: on disk through a temporary file and a rename, so a reader never sees half of it and a write that fails leaves the old one.

    The record must be there: one that was forgotten or renamed meanwhile does not come
    back with this file alone (:class:`AcquaintError`).
    """
    store = entity.store
    if store.root is None:
        entity[file] = text
        return
    # through a link, as a plain write would go: the rename must not replace the link itself
    path = Path(os.path.realpath(store.root / entity.key / file))
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        if "/" in file:  # ``digests/``: never the record's own folder
            path.parent.mkdir(exist_ok=True)
        is_there = path.exists()
        # until it has the mode of the file it replaces, nobody else reads it
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            0o600 if is_there else 0o666,
        )
        with open(fd, "w", encoding="utf-8", newline="\n") as whole:
            whole.write(text)
        if is_there:
            shutil.copymode(path, temporary)  # who may read it does not change
        os.replace(temporary, path)
    except FileNotFoundError as error:
        if (store.root / entity.key).is_dir():
            raise AcquaintError(
                f"{entity.key}/{file} is a link to a place that is not there, so it was not written"
            ) from error
        raise AcquaintError(
            f"{entity.key} is not there any more (forgotten, or renamed), so {file} was not written"
        ) from error
    finally:  # a failed rename (a file held open on Windows) must not leave the copy behind
        if temporary.exists():
            temporary.unlink()
