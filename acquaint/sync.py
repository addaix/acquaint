"""Private-repository sync for the data root: create the repository private, refuse anything else, guard every push.

``init`` creates the GitHub repository through ``gh`` as **private**, refuses to
continue unless ``gh repo view --json visibility`` reports ``PRIVATE``, makes the data
root its checkout, and installs a ``pre-push`` hook. The hook, and ``push`` and ``pull``
in Python, re-check that:

- the push goes through ``origin``, which has exactly one URL, the one recorded at init;
- no ``pushurl`` differs from it, and no ``url.*.pushInsteadOf`` rewrites it;
- that URL is one of the forms that name the recorded repository on github.com
  (:func:`github_urls`, the same list the hook spells out);
- ``gh`` reports the repository, on github.com whatever ``GH_HOST`` says, as private.

The hook is installed in the repository's shared hooks folder, executable, and
``core.hooksPath`` points at it by absolute path, so linked worktrees are guarded too and
a global ``core.hooksPath`` cannot silently disable it. ``init`` takes over only an empty
folder, or a clone of that same repository; it refuses any other existing repository.

What this does **not** protect, stated plainly:

- a private repository is access control, not encryption: the host can read it all;
- ``git push --no-verify`` skips the hook;
- whoever can change this repository's git config, or which ``gh`` runs on ``PATH``,
  controls what the guard sees;
- moving the data root breaks the absolute hook path until ``sync init
  --existing-only`` runs again (``sync push`` refuses in that state; a raw ``git push``
  does not);
- file names and commit messages carry people's names;
- deleting a folder does not remove it from history, other clones, or backups.

``git-remote-gcrypt``, which would encrypt contents, names and history, is not supported
yet: the guard does not recognise its internal push, so ``init`` refuses ``gcrypt::`` URLs.

Every ``git`` and ``gh`` call goes through ``run``, so tests can script ``gh`` while
``git`` runs for real.

The mechanism lives in the ``privsync`` package (stdlib only); this module is acquaint's
binding of it: the :data:`ACQUAINT` namespace (git config keys, the repository
description, the ``_index/`` ignore, the tombstone file that travels with a deleted
record) and the same functions raising :class:`acquaint.store.AcquaintError`.
"""

from __future__ import annotations

import functools
import os
from dataclasses import dataclass
from collections.abc import Sequence
from typing import Any

import privsync
from privsync import sync as _core
from privsync.sync import (  # noqa: F401  (re-exported: the module's public surface)
    BRANCH,
    GITHUB_HOST,
    Runner,
    _hook_path,
    _is_named,
    github_urls,
    run_command,
)

from acquaint.edit import TOMBSTONES
from acquaint.store import AcquaintError

__all__ = [
    "ACQUAINT",
    "BRANCH",
    "SyncNamespace",
    "GITHUB_HOST",
    "github_urls",
    "init",
    "pull",
    "push",
    "run_command",
    "sole_access",
    "status",
    "visibility",
]

@dataclass(frozen=True)
class SyncNamespace(privsync.SyncNamespace):
    """:class:`privsync.SyncNamespace`, rejecting a bad value with :class:`AcquaintError`."""

    def __post_init__(self) -> None:
        try:
            super().__post_init__()
        except privsync.PrivsyncError as error:
            raise AcquaintError(str(error)) from error


#: acquaint's own store: its git config keys, repository description and ignore list.
ACQUAINT = SyncNamespace(
    name="acquaint",
    command="acquaint sync",
    subject="profile data",
    store="profile",
    description="acquaint profile store (private)",
    gitignore="# generated, never synced\n_index/\n.DS_Store\n",
    shared_files=(TOMBSTONES,),
)


def _as_acquaint_error(func):
    """Raise :class:`AcquaintError` where the core raises ``PrivsyncError``, so callers keep one error type."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except privsync.PrivsyncError as error:
            raise AcquaintError(str(error)) from error

    return wrapper


def visibility(repo: str, *, run: Runner = run_command) -> str:
    """``PRIVATE``, ``PUBLIC`` or ``INTERNAL``, as ``gh`` reports it now for the repository on github.com."""
    return _call(_core.visibility, repo, run=run)


def sole_access(repo: str, *, run: Runner = run_command) -> tuple[bool, str]:
    """Whether only the repository's owner can read it, and why not (see :func:`privsync.sole_access`)."""
    return _call(_core.sole_access, repo, run=run)


def init(
    root: str | os.PathLike,
    repo: str,
    *,
    remote_url: str | None = None,
    create: bool = True,
    dry_run: bool = False,
    namespace: SyncNamespace = ACQUAINT,
    run: Runner = run_command,
) -> dict[str, Any]:
    """Make ``root`` a checkout of the private GitHub repository ``repo``, creating it (private) if needed."""
    return _call(
        _core.init,
        root,
        repo,
        remote_url=remote_url,
        create=create,
        dry_run=dry_run,
        namespace=namespace,
        run=run,
    )


def push(
    root: str | os.PathLike,
    *,
    message: str | None = None,
    entities: Sequence[str] = (),
    everything: bool = False,
    allow_markers: Sequence[str] = (),
    dry_run: bool = False,
    namespace: SyncNamespace = ACQUAINT,
    run: Runner = run_command,
) -> dict[str, Any]:
    """Commit, rebase onto the remote, and push, after re-checking the remote, the guard and the visibility (see :func:`privsync.push`)."""
    return _call(
        _core.push,
        root,
        message=message,
        entities=entities,
        everything=everything,
        allow_markers=allow_markers,
        dry_run=dry_run,
        namespace=namespace,
        run=run,
    )


def pull(
    root: str | os.PathLike,
    *,
    dry_run: bool = False,
    namespace: SyncNamespace = ACQUAINT,
    run: Runner = run_command,
) -> dict[str, Any]:
    """Re-check the remote and its visibility, then rebase local work onto it (uncommitted edits are stashed and restored)."""
    return _call(_core.pull, root, dry_run=dry_run, namespace=namespace, run=run)


def status(
    root: str | os.PathLike,
    *,
    check_visibility: bool = True,
    namespace: SyncNamespace = ACQUAINT,
    run: Runner = run_command,
) -> dict[str, Any]:
    """Whether the store is synced, where to, uncommitted changes, ahead/behind, the guard, and live visibility."""
    return _call(
        _core.status,
        root,
        check_visibility=check_visibility,
        namespace=namespace,
        run=run,
    )


@_as_acquaint_error
def _call(func, *args, **kwargs):
    return func(*args, **kwargs)
