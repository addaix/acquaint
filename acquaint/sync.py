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
"""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from acquaint.edit import TOMBSTONES
from acquaint.resources import data_text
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

BRANCH = "main"
GITHUB_HOST = "github.com"
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")
#: What a running writer leaves beside the data (``.asks.yaml.lock``, ``.said.yaml.1.2.tmp``):
#: never synced, in a store set up before these existed too (:func:`_ensure_ignored`).
_RUNTIME_IGNORES = (".*.lock", ".*.tmp")
_GITIGNORE = (
    "# generated, never synced\n_index/\n.DS_Store\n" + "\n".join(_RUNTIME_IGNORES) + "\n"
)
_GITATTRIBUTES = "# one line-ending convention on every machine, so records parse the same everywhere\n* text=auto eol=lf\n"

#: ``run(args, *, cwd=None)`` -> a ``CompletedProcess`` with text output. A runner shares the
#: caller's filesystem: a scoped push hands git its paths in a temporary file (#107).
Runner = Callable[..., Any]


@dataclass(frozen=True)
class SyncNamespace:
    """Everything that names the application using this mechanism: one value, so another app can reuse it unchanged.

    ``name`` prefixes the git config keys (``<name>.repo``, ``<name>.remote``) and the
    default commit messages; ``command`` is what error messages tell the user to run
    (``<command> init``, ``<command> push``); ``subject`` is what the guard refuses to push
    to a non-private repository ("profile data").
    """

    name: str = "acquaint"
    command: str = "acquaint sync"
    subject: str = "profile data"
    store: str = "profile"
    description: str = "acquaint profile store (private)"
    gitignore: str = _GITIGNORE

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", self.name):
            raise AcquaintError(
                f"namespace name {self.name!r} must be letters, digits and '-' (it prefixes git config keys)"
            )
        for field in ("command", "subject", "store"):
            if re.search(r"[\"`$\\\r\n]|__[A-Z]+__", getattr(self, field)):
                raise AcquaintError(
                    f"namespace {field} {getattr(self, field)!r} may not contain quotes, backticks, $, backslashes, line breaks or __TOKEN__s"
                )

    @property
    def repo_key(self) -> str:
        return f"{self.name}.repo"

    @property
    def remote_key(self) -> str:
        return f"{self.name}.remote"

    @property
    def init_message(self) -> str:
        return f"{self.name}: initialise store"

    def sync_message(self, stamp: str, what: str) -> str:
        return f"{self.name}: sync {stamp} ({what})"

    def hook_text(self) -> str:
        """The shipped pre-push guard with this namespace filled in."""
        values = {
            "NAME": self.name,
            "COMMAND": self.command,
            "SUBJECT": self.subject,
            "STORE": self.store,
        }
        return re.sub(
            r"__(NAME|COMMAND|SUBJECT|STORE)__",
            lambda m: values[m.group(1)],
            data_text("hooks/pre-push"),
        )


#: The default: acquaint's own store.
ACQUAINT = SyncNamespace()


def github_urls(repo: str) -> list[str]:
    """Every remote URL accepted for a GitHub repository. The pre-push hook spells out the same six forms.

    >>> github_urls("example/profiles")
    ['git@github.com:example/profiles.git', 'git@github.com:example/profiles', 'ssh://git@github.com/example/profiles.git', 'ssh://git@github.com/example/profiles', 'https://github.com/example/profiles.git', 'https://github.com/example/profiles']
    """
    return [
        f"git@github.com:{repo}.git",
        f"git@github.com:{repo}",
        f"ssh://git@github.com/{repo}.git",
        f"ssh://git@github.com/{repo}",
        f"https://github.com/{repo}.git",
        f"https://github.com/{repo}",
    ]


def _same_repo(url: str, repo: str) -> bool:
    return url.strip().lower() in {form.lower() for form in github_urls(repo)}


def run_command(
    args: Sequence[str], *, cwd: str | os.PathLike | None = None
) -> subprocess.CompletedProcess:
    """Run ``git`` or ``gh`` (``gh`` pinned to github.com), capturing text output."""
    args = list(args)
    env = {**os.environ, "GH_HOST": GITHUB_HOST} if args and args[0] == "gh" else None
    try:
        # git writes paths as UTF-8 bytes on every platform: read them as such (not in the
        # Windows code page), and keep any byte that is not UTF-8 as it was
        return subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            env=env,
        )
    except FileNotFoundError as error:
        raise AcquaintError(
            f"{args[0]} is not installed or not on PATH ({error})"
        ) from error


def _ok(run: Runner, args: Sequence[str], *, cwd=None, what: str) -> str:
    result = run(args, cwd=cwd)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise AcquaintError(
            f"{what} failed: {' '.join(args)}: {detail[-1] if detail else 'no output'}"
        )
    return (result.stdout or "").strip()


def _lines(root: Path, run: Runner, *args: str) -> list[str]:
    """Non-empty output lines of a git command; a missing config value is simply no lines."""
    return [
        line
        for line in (run(["git", *args], cwd=root).stdout or "").splitlines()
        if line.strip()
    ]


def visibility(repo: str, *, run: Runner = run_command) -> str:
    """``PRIVATE``, ``PUBLIC`` or ``INTERNAL``, as ``gh`` reports it now for the repository on github.com."""
    return _ok(
        run,
        ["gh", "repo", "view", repo, "--json", "visibility", "-q", ".visibility"],
        what="reading visibility",
    ).upper()


def sole_access(repo: str, *, run: Runner = run_command) -> tuple[bool, str]:
    """Whether only the repository's owner can read it, and why not: private, owned by a person (not an organisation), that person its only collaborator, no invitation pending.

    This decides whether profile edits may be committed and pushed without the operator
    reviewing the diff first: nobody else will see them.
    """
    found = run(
        [
            "gh",
            "api",
            f"repos/{repo}",
            "--jq",
            "[.private, .owner.login, .owner.type] | @tsv",
        ]
    )
    if found.returncode != 0:
        return False, f"could not read {repo} through gh"
    fields = (found.stdout or "").strip().split("\t")
    if len(fields) != 3:
        return False, f"unexpected answer from gh about {repo}"
    private, owner, owner_type = fields
    if private != "true":
        return False, f"{repo} is not private"
    if owner_type != "User":
        return (
            False,
            f"{repo} belongs to the organisation {owner}, whose members may read it",
        )
    people = run(
        ["gh", "api", f"repos/{repo}/collaborators", "--paginate", "--jq", ".[].login"]
    )
    if people.returncode != 0:
        return False, f"could not list the collaborators of {repo}"
    others = sorted({p for p in (people.stdout or "").split() if p} - {owner})
    if others:
        return False, f"{repo} has other collaborators: {', '.join(others)}"
    invited = run(["gh", "api", f"repos/{repo}/invitations", "--jq", ".[].invitee.login"])
    if invited.returncode != 0 or (invited.stdout or "").strip():
        return (
            False,
            f"{repo} has a pending invitation, or its invitations could not be read",
        )
    return True, f"{repo} is private and {owner} is its only collaborator"


def _require_private(repo: str, run: Runner, ns: SyncNamespace = ACQUAINT) -> str:
    seen = visibility(repo, run=run)
    if seen != "PRIVATE":
        raise AcquaintError(
            f"{repo} is {seen or 'of unknown visibility'}, not PRIVATE: refusing to put {ns.subject} in it"
        )
    return seen


def _configured(root: Path, run: Runner, ns: SyncNamespace) -> tuple[str, str]:
    if not (root / ".git").exists():
        raise AcquaintError(
            f"{root} is not a synced store yet: run `{ns.command} init --repo <owner>/<name>` first"
        )
    repo = next(iter(_lines(root, run, "config", "--get", ns.repo_key)), "")
    remote = next(iter(_lines(root, run, "config", "--get", ns.remote_key)), "")
    if not repo or not remote:
        raise AcquaintError(
            f"{root} is a git repository but was not set up by `{ns.command} init`"
        )
    if not _same_repo(remote, repo):
        raise AcquaintError(
            f"the recorded remote {remote!r} is not a url of the GitHub repository {repo}; refusing"
        )
    urls = _lines(root, run, "config", "--get-all", "remote.origin.url")
    if urls != [remote]:
        raise AcquaintError(
            f"origin must have exactly one url, {remote!r}, but has {urls}; refusing"
        )
    pushurls = _lines(root, run, "config", "--get-all", "remote.origin.pushurl")
    if pushurls not in ([], [remote]):
        raise AcquaintError(
            f"origin has a pushurl {pushurls} that differs from {remote!r}; refusing"
        )
    fetching = _lines(root, run, "remote", "get-url", "--all", "origin")
    pushing = _lines(root, run, "remote", "get-url", "--push", "--all", "origin")
    if pushing != fetching:
        raise AcquaintError(
            f"git would push origin to {pushing} but fetch from {fetching} (a url.*.pushInsteadOf rewrite?); refusing"
        )
    return repo, remote


# A conflicted file holds all three markers; requiring all of them spares a record that merely quotes one.
#: A conflict block's three marker lines; a line may end in white space, a CR included, as in
#: a file with Windows line endings, where git's ``$`` comes after the CR (#107, #113). No
#: control character goes into git's arguments.
_MARKER_PATTERNS = (
    "^<{7}( |[[:space:]]*$)",
    "^={7}[[:space:]]*$",
    "^>{7}( |[[:space:]]*$)",
)


def _git_z(
    root: Path, run: Runner, *args: str, ok: tuple[int, ...] = (0,), what: str
) -> list[str]:
    """NUL-separated output of a git command, so any file name comes back exactly (git quotes odd names otherwise)."""
    done = run(["git", *args], cwd=root)
    if done.returncode not in ok:
        raise AcquaintError(f"{what} failed: {(done.stderr or '').strip()}")
    return [p for p in (done.stdout or "").split("\0") if p]


def _conflicted(
    root: Path,
    run: Runner,
    *,
    markers: bool = True,
    allow: Sequence[str] = (),
    paths: Sequence[str] | None = None,
) -> list[str]:
    """Paths left unresolved in the working tree: unmerged index entries (never allowed), and with ``markers`` text files holding conflict markers.

    The marker scan covers the whole tree, or only ``paths`` (what a push is about to
    commit, so a record committed earlier with a quoted block is not re-judged on every
    push); ``allow``ed paths are let through.
    """
    unmerged = _git_z(
        root,
        run,
        "diff",
        "--name-only",
        "-z",
        "--diff-filter=U",
        what="listing unmerged files",
    )
    if not markers or paths == []:
        return sorted(unmerged)
    grep = [e for pattern in _MARKER_PATTERNS for e in ("-e", pattern)]
    # the whole tree, then only ``paths``: ``git grep`` takes no pathspec file, and one
    # argument per path can pass the Windows command-line limit on a large push (#107)
    found = _git_z(
        root,
        run,
        "--literal-pathspecs",
        "grep",
        "--untracked",
        "-I",
        "-l",
        "-z",
        "--all-match",
        "-E",
        *grep,
        ok=(0, 1),  # 1 is "no match"; anything else means the scan itself failed
        what=f"scanning {root} for conflict markers",
    )
    if paths:
        wanted = set(paths)
        found = [p for p in found if p in wanted]
    return sorted({*unmerged, *(p for p in found if p not in allow)})


def _refuse_conflicts(
    root: Path,
    run: Runner,
    *,
    doing: str,
    markers: bool = True,
    allow: Sequence[str] = (),
    paths: Sequence[str] | None = None,
) -> None:
    found = _conflicted(root, run, markers=markers, allow=allow, paths=paths)
    if found:
        raise AcquaintError(
            f"refusing to {doing}: unresolved conflicts in {', '.join(found)}. "
            "Resolve them in the data root (a kept `git stash` may hold your edits); "
            "if a record quotes a conflict block on purpose, `sync push --allow-markers <path>` lets that file through"
        )


def _allowed(root: Path, allow: Sequence[str]) -> frozenset[str]:
    """``allow`` as store-relative POSIX paths of existing files; refuses anything else (it is a safety bypass, so a typo must not pass quietly)."""
    if isinstance(allow, str):
        raise AcquaintError("allow_markers is a list of paths, not one string")
    paths = set()
    for entry in allow:
        name = PurePosixPath(entry.replace("\\", "/")).as_posix()
        if not (root / name).is_file():
            raise AcquaintError(
                f"--allow-markers {entry!r}: no such file in the store (a store-relative path like people/ada-lovelace/PROFILE.md, or a record id taken for a path?)"
            )
        paths.add(name)
    return frozenset(paths)


def _hook_path(root: Path, run: Runner) -> Path:
    effective = Path(
        _ok(
            run,
            ["git", "rev-parse", "--git-path", "hooks/pre-push"],
            cwd=root,
            what="locating the hook",
        )
    )
    return effective if effective.is_absolute() else root / effective


def _hook_active(root: Path, run: Runner, ns: SyncNamespace) -> bool:
    """Whether git will run the shipped guard here: the effective hook path holds it, unchanged and executable."""
    hook = _hook_path(root, run)
    if not hook.is_file() or hook.read_text(encoding="utf-8") != ns.hook_text():
        return False
    return sys.platform == "win32" or os.access(hook, os.X_OK)


def _install_hook(root: Path, run: Runner, ns: SyncNamespace) -> Path:
    common = Path(
        _ok(
            run,
            ["git", "rev-parse", "--git-common-dir"],
            cwd=root,
            what="locating the repository",
        )
    )
    hooks = (common if common.is_absolute() else root / common).resolve() / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "pre-push"
    hook.write_text(ns.hook_text(), encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    # Absolute on purpose: a relative core.hooksPath is not found from a linked worktree.
    _ok(
        run,
        ["git", "config", "core.hooksPath", hooks.as_posix()],
        cwd=root,
        what="pointing git at the pre-push guard",
    )
    return hook


def _check_existing_checkout(
    root: Path, repo: str, run: Runner, ns: SyncNamespace
) -> None:
    """Refuse to take over a repository that is neither this store nor a clone of ``repo``."""
    if not (root / ".git").exists():
        return
    recorded = next(iter(_lines(root, run, "config", "--get", ns.repo_key)), "")
    if recorded:
        if recorded.lower() != repo.lower():
            raise AcquaintError(
                f"{root} already syncs to {recorded}; refusing to point it at {repo}"
            )
        return
    origins = _lines(root, run, "config", "--get-all", "remote.origin.url")
    if not (len(origins) == 1 and _same_repo(origins[0], repo)):
        found = f"origin {', '.join(origins)}" if origins else "no origin"
        raise AcquaintError(
            f"{root} is already a git repository ({found}); {ns.name} takes over only an empty folder or a clone of {repo}"
        )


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
    if not _REPO_RE.match(repo):
        raise AcquaintError(f"repo is written owner/name, got {repo!r}")
    if remote_url is not None:
        if remote_url.strip().lower().startswith("gcrypt::"):
            raise AcquaintError(
                "gcrypt remotes are not supported yet: the pre-push guard does not recognise git-remote-gcrypt's own push"
            )
        if not _same_repo(remote_url, repo):
            raise AcquaintError(
                f"--remote-url {remote_url!r} is not a url of the GitHub repository {repo} (one of: {', '.join(github_urls(repo))}); "
                "the visibility check must cover the repository that receives the data"
            )
    root = Path(root)
    _check_existing_checkout(root, repo, run, namespace)
    plan = [
        f"gh repo view {repo} (create it with `gh repo create {repo} --private` if missing)"
        if create
        else f"gh repo view {repo}",
        f"refuse unless gh reports {repo} on github.com as PRIVATE",
        f"git init {root} (branch {BRANCH}), or adopt an existing clone of {repo}; origin = {remote_url or 'the repository SSH URL from gh'}",
        f"record {namespace.repo_key} and {namespace.remote_key} in the repository's git config",
        "install the pre-push guard (absolute core.hooksPath); commit and push the current store",
    ]
    if dry_run:
        return {"repo": repo, "root": str(root), "dry_run": True, "plan": plan}

    exists = run(["gh", "repo", "view", repo, "--json", "visibility"]).returncode == 0
    if not exists:
        if not create:
            raise AcquaintError(
                f"{repo} does not exist (drop --existing-only to create it, private)"
            )
        _ok(
            run,
            [
                "gh",
                "repo",
                "create",
                repo,
                "--private",
                "--description",
                namespace.description,
            ],
            what="creating the repository",
        )
    seen = _require_private(repo, run, namespace)
    url = remote_url or _ok(
        run,
        ["gh", "repo", "view", repo, "--json", "sshUrl", "-q", ".sshUrl"],
        what="reading the SSH URL",
    )
    if not _same_repo(url, repo):
        raise AcquaintError(f"gh reported {url!r} as the URL of {repo}; refusing")

    root.mkdir(parents=True, exist_ok=True)
    if not (root / ".git").exists():
        _ok(run, ["git", "init", "-q"], cwd=root, what="git init")
        _ok(
            run,
            ["git", "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}"],
            cwd=root,
            what="setting the branch",
        )
    if _lines(root, run, "config", "--get-all", "remote.origin.url"):
        run(["git", "config", "--unset-all", "remote.origin.url"], cwd=root)
        _ok(
            run,
            ["git", "config", "remote.origin.url", url],
            cwd=root,
            what="setting origin",
        )
    else:
        _ok(run, ["git", "remote", "add", "origin", url], cwd=root, what="adding origin")
    run(["git", "config", "--unset-all", "remote.origin.pushurl"], cwd=root)
    _ok(
        run,
        ["git", "config", namespace.repo_key, repo],
        cwd=root,
        what="recording the repository",
    )
    _ok(
        run,
        ["git", "config", namespace.remote_key, url],
        cwd=root,
        what="recording the remote",
    )
    for name, text in (
        (".gitignore", namespace.gitignore),
        (".gitattributes", _GITATTRIBUTES),
    ):
        if not (root / name).exists():
            (root / name).write_text(text, encoding="utf-8", newline="\n")
    hook = _install_hook(root, run, namespace)
    try:
        pushed = push(
            root,
            message=namespace.init_message,
            everything=True,
            namespace=namespace,
            run=run,
        )
    except AcquaintError as error:
        raise AcquaintError(
            f"the store is set up for {repo}, but the first push failed: {error}. Fix that, then run `{namespace.command} push`"
        ) from error
    return {
        "repo": repo,
        "root": str(root),
        "remote": url,
        "visibility": seen,
        "hook": str(hook),
        **{k: pushed[k] for k in ("committed", "pushed")},
    }


#: Files at the top of the store that belong to no record; a scoped push carries them only together with a deleted record.
STORE_FILES = (TOMBSTONES,)


def _changed_paths(root: Path, run: Runner) -> list[str]:
    """Every changed or untracked file, one path each (``-uall`` lists the files inside a new folder)."""
    done = run(
        ["git", "-c", "core.quotePath=false", "status", "--porcelain", "-z", "-uall"],
        cwd=root,
    )
    if done.returncode != 0:
        raise AcquaintError(f"git status failed: {(done.stderr or '').strip()}")
    paths: list[str] = []
    entries = iter(
        (done.stdout or "").split("\0")
    )  # not stripped: a leading space is part of the first entry
    for entry in entries:
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if (
            entry[0] in "RC" or entry[1] in "RC"
        ):  # the next entry is the rename's old name
            next(entries, None)
    return paths


def _entity_of(path: str) -> str | None:
    """The record folder a path belongs to (``people/ada-lovelace``), or ``None`` for a file at the top of the store."""
    parts = path.split("/")
    return "/".join(parts[:2]) if len(parts) > 2 else None


def _is_named(entity: str, message: str) -> bool:
    """Whether the record's id appears in ``message`` as a whole word (``ada`` is not named by ``canada``)."""
    slug = re.escape(entity.rsplit("/", 1)[-1])
    return re.search(rf"(?<![\w-]){slug}(?![\w-])", message, re.I) is not None


def _record_folders(root: Path, run: Runner, folders: Sequence[str]) -> list[str]:
    """``folders`` normalised and checked: ``kind/slug``, and present in the working tree or in git."""
    checked = []
    for folder in folders:
        parts = folder.strip("/").split("/")
        if len(parts) != 2 or not all(parts) or {".", ".."} & set(parts):
            raise AcquaintError(
                f"{folder!r} is not a record folder like people/ada-lovelace"
            )
        name = "/".join(parts)
        known = (
            (root / name).exists()
            or _lines(root, run, "ls-files", "--", name)
            or _lines(root, run, "log", "-1", "--format=%H", "--", name)
        )
        if not known:  # a deleted record is known from history, so a push of its deletion can be retried
            raise AcquaintError(f"no record folder {name} in {root} (a typo in the id?)")
        checked.append(name)
    return checked


def _head_files(root: Path, run: Runner, folder: str) -> list[str]:
    """The files under ``folder`` at ``HEAD``, NUL-separated so an odd name comes back exactly
    (git quotes a non-ASCII one otherwise, #113)."""
    return _git_z(
        root, run, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", folder,
        ok=(0, 128), what="listing the files at HEAD",  # 128: no commit yet, so none
    )  # fmt: skip


def _renamed_from(
    root: Path, run: Runner, entities: Sequence[str]
) -> dict[str, list[str]]:
    """``{new record folder: [old folders it looks renamed from]}``.

    A new folder (nothing of it in ``HEAD``) and a deleted one (everything of it in ``HEAD``
    gone from the working tree) of the same kind pair up when a file they share by relative
    path reads at least :data:`_RENAME_SIMILARITY` alike, which is what git itself calls a
    rename. A record deleted for good, with nothing like it new, pairs with nothing.
    """
    found: dict[str, list[str]] = {}
    for new in entities:
        if _head_files(root, run, new) or not (root / new).exists():
            continue  # not a new folder
        kind = new.split("/")[0]
        for old in _lines(root, run, "ls-tree", "-d", "--name-only", "HEAD", f"{kind}/"):
            if old in entities:
                continue
            tracked = _head_files(root, run, old)
            if not tracked or any((root / p).exists() for p in tracked):
                continue  # not deleted
            for path in tracked:
                twin = root / new / path[len(old) + 1 :]
                if twin.is_file() and _alike(root, run, path, twin):
                    found.setdefault(new, []).append(old)
                    break
    return found


#: How alike (0 to 1) two versions of a file read before they are taken for one file renamed.
_RENAME_SIMILARITY = 0.5


def _alike(root: Path, run: Runner, head_path: str, now: Path) -> bool:
    before = run(["git", "show", f"HEAD:{head_path}"], cwd=root)
    if before.returncode != 0:
        return False
    try:
        after = now.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return (
        difflib.SequenceMatcher(None, before.stdout or "", after).ratio()
        >= _RENAME_SIMILARITY
    )


def _plan(
    root: Path,
    run: Runner,
    entities: Sequence[str],
    message: str | None,
    ns: SyncNamespace = ACQUAINT,
) -> dict[str, Any]:
    """What a push would commit: the changed paths, the records they belong to, and those the message leaves unnamed."""
    changed = _changed_paths(root, run)
    if entities:
        inside = tuple(f"{e}/" for e in entities)
        carries_store_files = any(
            not (root / e).exists() for e in entities
        )  # a deleted record: its tombstone goes with it
        changed = [
            p
            for p in changed
            if p.startswith(inside) or (carries_store_files and p in STORE_FILES)
        ]
    renamed = _renamed_from(root, run, entities) if entities else {}
    if renamed:
        pairs = "; ".join(f"{n} from {', '.join(o)}" for n, o in renamed.items())
        ids = " ".join([*entities, *(o for olds in renamed.values() for o in olds)])
        raise AcquaintError(
            f"this looks like a rename ({pairs}): push both ids (`{ns.command} push {ids}`) "
            "so the old folder's deletion goes with the new one; links in other records that "
            "were rewritten for the rename are pushed by naming those records too"
        )
    touched = sorted({e for e in map(_entity_of, changed) if e})
    unnamed = [e for e in touched if message and not _is_named(e, message)]
    return {
        "changed": changed,
        "entities": touched,
        "unnamed": [] if entities else unnamed,
    }


@contextmanager
def _pathspec_file(paths: Sequence[str]) -> Iterator[list[str]]:
    """The arguments that hand git ``paths`` through a temporary file, NUL-separated: one
    argument however many paths, where one per path can pass the Windows command-line
    limit on a large push (#107). An empty list is refused: an empty pathspec file means
    every path to git."""
    if not paths:
        raise ValueError("no paths: an empty pathspec would mean every path")
    with tempfile.TemporaryDirectory(
        prefix="acquaint-pathspec-", ignore_cleanup_errors=True
    ) as folder:  # a scanner holding the file at cleanup must not fail a done commit
        spec = Path(folder) / "pathspec"
        spec.write_bytes(b"\0".join(p.encode("utf-8", "surrogateescape") for p in paths))
        yield ["--pathspec-from-file", str(spec), "--pathspec-file-nul"]


def _staged(root: Path, run: Runner, paths: Sequence[str]) -> list[str]:
    """Those of ``paths`` the index now differs from ``HEAD`` in: a file added and then deleted in scope is no longer one (``git commit --only`` refuses a path git does not know)."""
    done = run(["git", "diff", "--cached", "--no-renames", "--name-only", "-z"], cwd=root)
    if done.returncode != 0:
        raise AcquaintError(f"git diff --cached failed: {(done.stderr or '').strip()}")
    staged = {p for p in (done.stdout or "").split("\0") if p}
    return [p for p in paths if p in staged]


def _commit(
    root: Path,
    run: Runner,
    plan: dict[str, Any],
    *,
    message: str | None,
    scoped: bool,
    ns: SyncNamespace,
) -> bool:
    """Commit the planned paths (only those when ``scoped``; literal pathspecs, so no glob in a file name matches more)."""
    changed, touched = plan["changed"], plan["entities"]
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    listed = ", ".join(e.rsplit("/", 1)[-1] for e in touched) or f"{len(changed)} files"
    add = ["git", "--literal-pathspecs", "add", "-A"]
    commit = ["git", "--literal-pathspecs", "commit", "-q"]
    commit += ["-m", message or ns.sync_message(stamp, listed)]
    if not scoped:
        _ok(run, add, cwd=root, what="git add")
        _ok(run, commit, cwd=root, what="git commit")
        return True
    with _pathspec_file(changed) as spec:
        _ok(run, [*add, *spec], cwd=root, what="git add (git 2.25 or later is needed)")
    staged = _staged(root, run, changed)
    if not staged:  # every path in scope cancelled out (added, then deleted)
        return False
    with _pathspec_file(staged) as spec:
        _ok(run, [*commit, "--only", *spec], cwd=root, what="git commit")
    return True


def _ensure_ignored(root: Path, patterns: Sequence[str] = _RUNTIME_IGNORES) -> None:
    """Add the :data:`_RUNTIME_IGNORES` a store's ``.gitignore`` lacks (a store set up before they existed)."""
    path = root / ".gitignore"
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    missing = [p for p in patterns if p not in text.splitlines()]
    if missing:
        sep = "" if text.endswith("\n") or not text else "\n"
        path.write_text(
            text + sep + "\n".join(missing) + "\n", encoding="utf-8", newline="\n"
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
    """Commit, rebase onto the remote, and push, after re-checking the remote, the guard and the visibility.

    ``entities`` are record folders (``people/ada-lovelace``): only those, plus
    :data:`STORE_FILES` when one of them is a deleted record, are committed; everything else stays
    uncommitted, so one session does not sweep up another's unfinished records. Without
    ``entities`` every change is committed, but when a ``message`` is given it must name
    each record being committed (its id appears in the text as a word) unless
    ``everything`` is set; a message naming only some of them is refused, listing the
    rest. A file holding conflict markers is refused, unless its store-relative path is in
    ``allow_markers`` (a record that quotes a conflict block on purpose). With no ``message`` the default one lists the records. A renamed record needs both its old and new folder named.
    """
    root = Path(root)
    repo, remote = _configured(root, run, namespace)
    if (
        not dry_run and namespace is ACQUAINT
    ):  # another app's store keeps its own .gitignore
        _ensure_ignored(root)
    scoped = bool(entities)
    allowed = _allowed(root, allow_markers)
    try:
        plan = _plan(root, run, _record_folders(root, run, entities), message, namespace)
    except AcquaintError as refused:
        if not dry_run:
            raise
        return {"repo": repo, "dry_run": True, "refused": str(refused)}
    unnamed = [] if everything else plan["unnamed"]
    if dry_run:
        return {
            "repo": repo,
            "dry_run": True,
            "would_commit": len(plan["changed"]),
            "entities": plan["entities"],
            "unnamed_in_message": unnamed,
            "conflicted": _conflicted(root, run, allow=allowed, paths=plan["changed"]),
        }
    if unnamed:
        raise AcquaintError(
            f"the message does not name {', '.join(unnamed)}, which would be committed with it. "
            f"Name them, push only your own records (`{namespace.command} push <id> ...`), or pass --all to commit everything"
        )
    if not _hook_active(root, run, namespace):
        raise AcquaintError(
            f"the pre-push guard is not active in {root} (moved data root, a changed core.hooksPath, or a hook that is not executable); "
            f"run `{namespace.command} init --repo {repo} --existing-only` first"
        )
    _require_private(repo, run, namespace)
    _refuse_conflicts(
        root, run, doing="commit and push", allow=allowed, paths=plan["changed"]
    )  # nothing is unresolved from here on, so anything after is new
    committed = bool(plan["changed"]) and _commit(
        root, run, plan, message=message, scoped=scoped, ns=namespace
    )
    if run(["git", "rev-parse", "--verify", "HEAD"], cwd=root).returncode != 0:
        return {
            "repo": repo,
            "committed": False,
            "pushed": False,
            "note": "nothing to push yet",
        }
    if run(["git", "fetch", "-q", "origin", BRANCH], cwd=root).returncode == 0:
        _ok(
            run,
            ["git", "rebase", "-q", "--autostash", f"origin/{BRANCH}"],
            cwd=root,
            what="rebasing onto the remote",
        )
    _ok(
        run,
        ["git", "push", "-q", "-u", "origin", f"HEAD:{BRANCH}"],
        cwd=root,
        what="git push (the pre-push guard may have refused)",
    )
    # `rebase --autostash` exits 0 when re-applying another session's uncommitted edits conflicts.
    _refuse_conflicts(
        root,
        run,
        doing="finish: your commits were pushed, but uncommitted edits now conflict with the remote",
        markers=False,
    )
    return {
        "repo": repo,
        "remote": remote,
        "committed": committed,
        "changed_files": len(plan["changed"]),
        "entities": plan["entities"],
        "pushed": True,
    }


def pull(
    root: str | os.PathLike,
    *,
    dry_run: bool = False,
    namespace: SyncNamespace = ACQUAINT,
    run: Runner = run_command,
) -> dict[str, Any]:
    """Re-check the remote and its visibility, then rebase local work onto it (uncommitted edits are stashed and restored)."""
    root = Path(root)
    repo, remote = _configured(root, run, namespace)
    if dry_run:
        return {
            "repo": repo,
            "dry_run": True,
            "plan": [f"git pull --rebase --autostash origin {BRANCH}"],
        }
    _require_private(repo, run, namespace)
    _refuse_conflicts(
        root, run, doing="pull", markers=False
    )  # unmerged entries only: marker text in a committed record is push's business
    _ok(
        run,
        ["git", "pull", "-q", "--rebase", "--autostash", "origin", BRANCH],
        cwd=root,
        what="git pull",
    )
    # `git pull --autostash` exits 0 when re-applying the stash conflicts, leaving markers.
    _refuse_conflicts(root, run, doing="finish the pull", markers=False)
    head = _ok(
        run, ["git", "rev-parse", "--short", "HEAD"], cwd=root, what="git rev-parse"
    )
    return {"repo": repo, "remote": remote, "pulled": True, "head": head}


def status(
    root: str | os.PathLike,
    *,
    check_visibility: bool = True,
    namespace: SyncNamespace = ACQUAINT,
    run: Runner = run_command,
) -> dict[str, Any]:
    """Whether the store is synced, where to, uncommitted changes, ahead/behind, the guard, and live visibility.

    With ``check_visibility``, ``auto_commit`` says whether edits may be committed and pushed
    without the operator reviewing them first (:func:`sole_access`), and
    ``auto_commit_reason`` says why or why not.
    """
    root = Path(root)
    if not (root / ".git").exists():
        return {
            "synced": False,
            "root": str(root),
            "note": f"not set up: {namespace.command} init --repo <owner>/<name>",
        }
    repo, remote = _configured(root, run, namespace)
    dirty = _changed_paths(root, run)
    result: dict[str, Any] = {
        "synced": True,
        "root": str(root),
        "repo": repo,
        "remote": remote,
        "uncommitted": len(dirty),
        "hook_installed": _hook_active(root, run, namespace),
    }
    if check_visibility:
        result["visibility"] = visibility(repo, run=run)
        sole, why = sole_access(repo, run=run)
        result.update(auto_commit=sole, auto_commit_reason=why)
        if run(["git", "fetch", "-q", "origin", BRANCH], cwd=root).returncode == 0:
            counts = _ok(
                run,
                ["git", "rev-list", "--left-right", "--count", f"HEAD...origin/{BRANCH}"],
                cwd=root,
                what="comparing with the remote",
            )
            ahead, behind = (int(n) for n in counts.split())
            result.update(ahead=ahead, behind=behind)
    return result
