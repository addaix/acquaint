"""Assets: a record's pictures, logos, documents and templates, addressed by a stable id in a manifest, the bytes in a blob store (#41).

An entity folder may hold ``assets/manifest.yaml``:

.. code-block:: yaml

    assets:
      - id: headshot.square          # the stable key a reader asks for
        kind: photo                  # photo | logo | sound | document | template
        label: clear                 # the disclosure label, as for a fact
        alt: Ada, head and shoulders
        usage: profile pictures
        blob: 3f2a...                # sha256 of the bytes in the blob store; or ``url`` for a public one
        source: operator
        recorded: 2026-11-09
        review_by: 2027-05-09        # optional
        status: current              # current | proposed | retired

The git data repository never holds the bytes (binaries grow history for ever and survive
deletion in every clone). They live in a blob store keyed by sha256, any
``MutableMapping[str, bytes]``: by default a ``dol`` folder named by ``assets_dir`` (the
argument, ``$ACQUAINT_ASSETS_DIR``, ``assets_dir`` in the config file, else
``~/.local/share/acquaint-assets``), refused when inside the data root. An S3 or in-memory
mapping swaps in without any manifest changing, because a manifest names a hash, not a place.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import threading
import time
from collections.abc import Callable, Mapping, MutableMapping
from datetime import date
from pathlib import Path
from typing import Any

from acquaint.records import dump_yaml, load_yaml_audited, source_problem
from acquaint.store import (
    AcquaintError,
    Store,
    _configured_value,
    _xdg_dir,
)
from acquaint.trust import LABELS, is_iso_date

__all__ = [
    "ASSETS_DIR_ENVVAR",
    "KINDS",
    "MANIFEST",
    "add_asset",
    "asset_problems",
    "assets_dir",
    "blob_store",
    "binary_files",
    "blob_lock",
    "blobs_of",
    "gc_assets",
    "get_asset",
    "list_assets",
    "release_blobs",
]

MANIFEST = "assets/manifest.yaml"
ASSETS_DIR_ENVVAR = "ACQUAINT_ASSETS_DIR"
KINDS = ("photo", "logo", "sound", "document", "template")
STATUSES = ("current", "proposed", "retired")
_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*")
_HASH_RE = re.compile(r"[0-9a-f]{64}")
_VARIANT_KEYS = frozenset({"blob", "url", "alt", "name", "usage"})
_KEYS = frozenset(
    {
        "id",
        "kind",
        "label",
        "alt",
        "usage",
        "blob",
        "url",
        "name",
        "type",
        "variants",
        "source",
        "recorded",
        "review_by",
        "published_at",
        "status",
    }
)
#: Extensions of files that must not sit in an entity folder (bytes belong in the blob store).
_BINARY_SUFFIXES = frozenset(
    ".png .jpg .jpeg .gif .webp .heic .bmp .tiff .ico .pdf .zip .gz .tar .7z .mp3 .wav .m4a "
    ".flac .ogg .mp4 .mov .webm .mkv .woff .woff2 .ttf .otf .docx .xlsx .pptx .key .psd "
    ".tif .doc .xls .ppt .avif .heif .odt .rtf .epub".split()
)


def under(path: str | os.PathLike, root: str | os.PathLike) -> bool:
    """Whether ``path`` is ``root`` or somewhere below it (symlinks resolved)."""
    a, b = Path(path).expanduser().resolve(), Path(root).expanduser().resolve()
    return a == b or b in a.parents


def inside(path: str | os.PathLike, root: str | os.PathLike) -> bool:
    """Whether ``path`` is ``root`` or under it, or ``root`` is under ``path``: symlinks resolved, case-insensitive filesystems compared by identity."""
    a, b = Path(path).expanduser().resolve(), Path(root).expanduser().resolve()
    if a == b or b in a.parents or a in b.parents:
        return True
    for low, high in ((a, b), (b, a)):  # same file under another spelling (case, bind)
        for parent in (high, *high.parents):
            try:
                if low.exists() and parent.exists() and os.path.samefile(low, parent):
                    return True
            except OSError:
                continue
    return False


def assets_dir(
    path: str | os.PathLike | None = None,
    *,
    data_root: Path | None = None,
    from_config: bool = False,
) -> Path:
    """The blob folder: the argument, else ``$ACQUAINT_ASSETS_DIR``, else ``assets_dir`` in the config, else ``~/.local/share/acquaint-assets``; never inside the data root (or holding it).

    The environment variable and the config must hold absolute paths (``from_config``
    applies that rule to a value given directly, for tests).
    """
    given = path
    chosen: Any = given
    absolute_only = from_config
    if not chosen:
        chosen, absolute_only = os.environ.get(ASSETS_DIR_ENVVAR), True
    if not chosen:
        chosen = _configured_value("assets_dir")
    if chosen and absolute_only and not os.path.isabs(os.path.expanduser(str(chosen))):
        raise AcquaintError(f"the asset folder must be an absolute path, got {chosen!r}")
    folder = (
        Path(os.path.abspath(os.path.expanduser(str(chosen))))
        if chosen
        else _xdg_dir("XDG_DATA_HOME", ".local/share", "LOCALAPPDATA") / "acquaint-assets"
    )
    if data_root is not None and inside(folder, data_root):
        raise AcquaintError(
            f"the asset folder {folder} and the data root {data_root} overlap, and the data root is a git checkout: bytes never go there; choose another `assets_dir`"
        )
    return folder


def blob_store(
    path: str | os.PathLike | None = None, *, data_root: Path | None = None
) -> MutableMapping[str, bytes]:
    """The default blob store: a ``dol`` folder of bytes named by sha256 (made on first write)."""
    from dol import Files

    folder = assets_dir(path, data_root=data_root)
    folder.mkdir(parents=True, exist_ok=True)
    return Files(str(folder))


# ------------------------------------------------------------------------- manifest


def _entries(entity_text: str) -> list[dict]:
    data, errors, _ = load_yaml_audited(entity_text)
    if (
        errors
        or not isinstance(data, Mapping)
        or not isinstance(data.get("assets"), list)
    ):
        return []
    return [dict(e) for e in data["assets"] if isinstance(e, Mapping)]


def list_assets(store: Store, ref: str) -> list[dict]:
    """The manifest entries of an entity (``[]`` when it has none or it does not parse; lint says why)."""
    entity = store[store.find(ref)]
    return _entries(entity.text(MANIFEST))


def valid_blob(value: Any) -> str | None:
    """``value`` as a blob key when it is exactly a lowercase sha256, else ``None``: never a path, never another spelling of a hash."""
    return value if isinstance(value, str) and _HASH_RE.fullmatch(value) else None


def blobs_of(store: Store, ref: str) -> set[str]:
    """The valid blob hashes an entity's manifest names, variants included."""
    found = set()
    for entry in list_assets(store, ref):
        names = [entry.get("blob")]
        variants = entry.get("variants")
        if isinstance(variants, Mapping):
            names += [v.get("blob") for v in variants.values() if isinstance(v, Mapping)]
        found |= {h for h in map(valid_blob, names) if h}
    return found


def unreadable_manifests(store: Store) -> list[str]:
    """Store keys whose manifest cannot be read: while any exists, no blob can be shown to be unused."""
    bad = []
    for key in store:
        entity = store[key]
        if MANIFEST not in entity:
            continue
        data, errors, _ = load_yaml_audited(entity.text(MANIFEST))
        if (
            errors
            or not isinstance(data, Mapping)
            or not isinstance(data.get("assets"), list)
        ):
            bad.append(key)
    return bad


def _write(store: Store, key: str, entries: list[dict]) -> None:
    store.files[f"{key}/{MANIFEST}"] = dump_yaml({"assets": entries})


def add_asset(
    store: Store,
    blobs: MutableMapping[str, bytes],
    ref: str,
    asset_id: str,
    data: bytes,
    *,
    kind: str,
    label: str,
    source: str,
    alt: str = "",
    usage: str = "",
    name: str = "",
    status: str = "current",
    today: str | None = None,
) -> dict:
    """Store ``data`` in ``blobs`` under its sha256 and write (or replace) the manifest entry ``asset_id``; returns the entry."""
    key = store.find(ref)
    if not _ID_RE.fullmatch(asset_id):
        raise AcquaintError(f"asset id {asset_id!r}: dotted words like headshot.square")
    if kind not in KINDS:
        raise AcquaintError(f"kind must be one of {', '.join(KINDS)}")
    if label not in LABELS:
        raise AcquaintError(f"label must be one of {', '.join(LABELS)}")
    if status not in STATUSES:
        raise AcquaintError(f"status must be one of {', '.join(STATUSES)}")
    if problem := source_problem(f"[source: {source}]"):
        raise AcquaintError(f"source: {problem}")
    digest = hashlib.sha256(data).hexdigest()
    entry = {
        "id": asset_id,
        "kind": kind,
        "label": label,
        "blob": digest,
        "source": source,
        "recorded": today or date.today().isoformat(),
        "status": status,
        **{k: v for k, v in (("alt", alt), ("usage", usage), ("name", name)) if v},
    }
    blobs[digest] = data
    entries = [e for e in list_assets(store, key) if e.get("id") != asset_id]
    _write(store, key, [*entries, entry])
    return entry


def get_asset(
    store: Store,
    blobs: Mapping[str, bytes],
    ref: str,
    asset_id: str,
    *,
    variant: str | None = None,
) -> dict:
    """``{"entry", "bytes"}`` of an asset by id (``variant`` picks one named in the entry's ``variants``); a ``url`` asset has no bytes here."""
    entry = next((e for e in list_assets(store, ref) if e.get("id") == asset_id), None)
    if entry is None:
        raise AcquaintError(f"no asset {asset_id!r} on {ref}")
    chosen = entry
    if variant:
        variants = (
            entry.get("variants") if isinstance(entry.get("variants"), Mapping) else {}
        )
        if variant not in variants or not isinstance(variants[variant], Mapping):
            raise AcquaintError(f"asset {asset_id!r} has no usable variant {variant!r}")
        chosen = {
            **entry,
            **{k: v for k, v in variants[variant].items() if k in _VARIANT_KEYS},
        }
    digest = chosen.get("blob")
    if digest is None:
        return {"entry": chosen, "bytes": None}
    key = valid_blob(digest)
    if key is None:
        raise AcquaintError(
            f"asset {asset_id!r}: its blob is not a sha256 (lint says more)"
        )
    try:
        return {"entry": chosen, "bytes": bytes(blobs[key])}
    except KeyError:
        raise AcquaintError(
            f"asset {asset_id!r}: the bytes ({key[:12]}…) are not in this blob store"
        ) from None


def release_blobs(
    store: Store,
    blobs: MutableMapping[str, bytes],
    hashes: set[str],
    *,
    keep_for: str | None = None,
) -> list[str]:
    """Delete from ``blobs`` each of ``hashes`` that no other entity's manifest names; returns those deleted."""
    if bad := [k for k in unreadable_manifests(store) if k != keep_for]:
        raise AcquaintError(
            f"the bytes are kept: the manifest of {', '.join(bad)} cannot be read, so they cannot be shown to be unused; fix it and run forget's cleanup again"
        )
    still = set()
    for key in store:
        if key != keep_for:
            still |= blobs_of(store, key)
    gone = []
    for digest in sorted(h for h in hashes - still if valid_blob(h)):
        if digest in blobs:
            del blobs[digest]
            gone.append(digest)
    return gone


_ANY_HASH = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")


def _hashes_anywhere(store: Store) -> set[str]:
    """Every sha256-looking token (any case) in any file of the data, whatever folder it sits in or how damaged its manifest: a blob so named is kept. Errs only toward keeping."""
    found: set[str] = set()
    for name in list(store.files):
        if name.startswith(".git/") or "/.git/" in name:
            continue
        try:
            found |= {m.lower() for m in _ANY_HASH.findall(store.files[name])}
        except Exception:  # noqa: BLE001 - a file that cannot be read cannot clear a blob; keep scanning
            continue
    return found


def gc_assets(
    store: Store,
    blobs: MutableMapping[str, bytes],
    *,
    dry_run: bool = False,
    min_age: float = 0.0,
    mtime: Callable[[str], float] | None = None,
    now: float | None = None,
) -> dict[str, list[str]]:
    """``{"unreferenced", "deleted"}``: the sha256-keyed blobs no file of the data names, and those removed (none on ``dry_run``).

    A hash named anywhere in the data counts (so a damaged or unaddressable record keeps
    its bytes); keys that are not hashes are never touched; a manifest that cannot be
    read stops the sweep. ``min_age`` (seconds) spares blobs younger than that, judged by
    ``mtime(key)``: another clone may have added bytes whose manifest has not reached
    this one. A mapping with no ``mtime`` needs ``min_age=0``.
    """
    if bad := unreadable_manifests(store):
        raise AcquaintError(
            f"nothing is swept: the manifest of {', '.join(bad)} cannot be read, so no blob can be shown to be unused; fix it first"
        )
    if min_age > 0 and mtime is None:
        raise AcquaintError(
            "this blob store has no age for its blobs: pass min_age=0 (older_than_days 0) to sweep it anyway"
        )
    named = _hashes_anywhere(store)
    current = time.time() if now is None else now
    unreferenced = sorted(
        k
        for k in blobs
        if valid_blob(k)
        and k not in named
        and (min_age <= 0 or current - mtime(k) >= min_age)
    )
    deleted = []
    if not dry_run:
        for digest in unreferenced:
            del blobs[digest]
            deleted.append(digest)
    return {"unreferenced": unreferenced, "deleted": deleted}


_process_locks: dict[str, threading.Lock] = {}
_process_locks_guard = threading.Lock()


@contextlib.contextmanager
def blob_lock(folder: str | os.PathLike | None, *, timeout: float = 30.0):
    """Hold the exclusive right to add or sweep blobs in ``folder`` (an OS lock on ``.blobs.lock`` there; a process lock when there is no folder, e.g. an in-memory store).

    An add writes the bytes and then the manifest entry; a sweep holding this lock cannot
    run in between and delete the bytes as unreferenced.
    """
    name = str(Path(folder).resolve()) if folder is not None else "(memory)"
    with _process_locks_guard:
        guard = _process_locks.setdefault(name, threading.Lock())
    if not guard.acquire(timeout=timeout):
        raise AcquaintError(f"the blob store {name} is busy (waited {timeout:g}s)")
    handle = None
    try:
        if folder is not None:
            try:
                import fcntl
            except (
                ImportError
            ):  # Windows: the process lock only (another process is not excluded there)
                fcntl = None
            if fcntl is not None:
                Path(folder).mkdir(parents=True, exist_ok=True)
                handle = open(Path(folder) / ".blobs.lock", "a")
                deadline = time.monotonic() + timeout
                while True:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise AcquaintError(
                                f"the blob store {name} is busy (another process holds it; waited {timeout:g}s)"
                            ) from None
                        time.sleep(0.05)
        yield
    finally:
        if handle is not None:
            handle.close()  # closing releases the flock
        guard.release()


# --------------------------------------------------------------------------- lint


def asset_problems(text: str, *, today: str) -> list[tuple[str, str, str]]:
    """``(severity, rule, message)`` for one ``assets/manifest.yaml``: shape, ids, kind, exactly one of blob/url, label, source, dates."""
    data, errors, _ = load_yaml_audited(text)
    if errors:
        return [("error", "unparseable", e) for e in errors]
    if not isinstance(data, Mapping) or not isinstance(data.get("assets"), list):
        return [
            (
                "error",
                "assets-shape",
                "the manifest must be a mapping with an `assets:` list",
            )
        ]
    found: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for index, entry in enumerate(data["assets"], start=1):
        where = f"asset #{index}"
        if not isinstance(entry, Mapping):
            found.append(("error", "assets-shape", f"{where} must be a mapping"))
            continue
        name = str(entry.get("id") or "")
        where = f"asset {name}" if _ID_RE.fullmatch(name) else where
        if not _ID_RE.fullmatch(name):
            found.append(
                (
                    "error",
                    "assets-shape",
                    f"{where}: id is dotted words like headshot.square",
                )
            )
        elif name in seen:
            found.append(
                ("error", "assets-duplicate", f"{where}: the id is listed twice")
            )
        seen.add(name)
        for key in sorted(set(map(str, entry)) - _KEYS):
            found.append(
                (
                    "error",
                    "assets-shape",
                    f"{where}: unknown key {key!r}"
                    if _ID_RE.fullmatch(key)
                    else f"{where}: unknown key",
                )
            )
        if entry.get("kind") not in KINDS:
            found.append(
                (
                    "error",
                    "assets-shape",
                    f"{where}: kind must be one of {', '.join(KINDS)}",
                )
            )
        if (entry.get("blob") is None) == (entry.get("url") is None):
            found.append(
                ("error", "assets-shape", f"{where}: give exactly one of blob and url")
            )
        if entry.get("blob") is not None and not _HASH_RE.fullmatch(str(entry["blob"])):
            found.append(
                ("error", "assets-shape", f"{where}: blob is a sha256 in lowercase hex")
            )
        variants = entry.get("variants")
        for vname, variant in variants.items() if isinstance(variants, Mapping) else []:
            if not isinstance(variant, Mapping) or set(map(str, variant)) - _VARIANT_KEYS:
                found.append(
                    (
                        "error",
                        "assets-shape",
                        f"{where}: variant {_ID_RE.fullmatch(str(vname)) and vname or '?'} must be a mapping of {', '.join(sorted(_VARIANT_KEYS))}",
                    )
                )
            elif variant.get("blob") is not None and not valid_blob(variant["blob"]):
                found.append(
                    (
                        "error",
                        "assets-shape",
                        f"{where}: a variant's blob is a sha256 in lowercase hex",
                    )
                )
        if variants is not None and not isinstance(variants, Mapping):
            found.append(
                ("error", "assets-shape", f"{where}: variants must be a mapping")
            )
        if entry.get("label") not in LABELS:
            found.append(
                (
                    "error",
                    "assets-unlabelled",
                    f"{where}: label must be one of {', '.join(LABELS)}",
                )
            )
        source = entry.get("source")
        if (
            not isinstance(source, str)
            or "]" in source
            or "\n" in source
            or source_problem(f"[source: {source}]")
        ):
            found.append(
                (
                    "error",
                    "assets-unsourced",
                    f"{where} has no usable source (a date alone is not one)",
                )
            )
        for field in ("recorded", "review_by", "published_at"):
            if entry.get(field) is not None and not is_iso_date(str(entry[field])):
                found.append(
                    ("error", "assets-date", f"{where}: {field} must be YYYY-MM-DD")
                )
        if entry.get("recorded") is None:
            found.append(("error", "assets-date", f"{where} has no recorded date"))
        if entry.get("status") is not None and entry["status"] not in STATUSES:
            found.append(
                (
                    "error",
                    "assets-shape",
                    f"{where}: status must be one of {', '.join(STATUSES)}",
                )
            )
        review = entry.get("review_by")
        if review is not None and is_iso_date(str(review)) and str(review) < today:
            found.append(
                ("warning", "assets-review", f"{where} was due for review on {review}")
            )
    return found


_TEXT_SUFFIXES = frozenset(".md .yaml .yml .json .jsonl .txt .toml .csv".split())


def binary_files(names: list[str], read: Any = None) -> list[str]:
    """The entries of ``names`` (file names inside an entity folder) that look like binaries: by suffix, or (with ``read``, a name -> text function) by a NUL or replacement character in a file that is not a known text type."""
    found = []
    for n in names:
        suffix = Path(n).suffix.lower()
        if suffix in _BINARY_SUFFIXES:
            found.append(n)
        elif read is not None and suffix not in _TEXT_SUFFIXES:
            try:
                head = read(n)[:4096]
            except Exception:  # noqa: BLE001 - unreadable counts as suspicious
                found.append(n)
                continue
            if "\x00" in head or "�" in head:
                found.append(n)
    return found
