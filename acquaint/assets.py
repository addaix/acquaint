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

import hashlib
import os
import re
from collections.abc import Mapping, MutableMapping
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
    "blobs_of",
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
_KEYS = frozenset(
    {
        "id", "kind", "label", "alt", "usage", "blob", "url", "name", "type", "variants",
        "source", "recorded", "review_by", "published_at", "status",
    }
)
#: Extensions of files that must not sit in an entity folder (bytes belong in the blob store).
_BINARY_SUFFIXES = frozenset(
    ".png .jpg .jpeg .gif .webp .heic .bmp .tiff .ico .pdf .zip .gz .tar .7z .mp3 .wav .m4a "
    ".flac .ogg .mp4 .mov .webm .mkv .woff .woff2 .ttf .otf .docx .xlsx .pptx .key .psd".split()
)


def assets_dir(path: str | os.PathLike | None = None, *, data_root: Path | None = None) -> Path:
    """The blob folder: the argument, else ``$ACQUAINT_ASSETS_DIR``, else ``assets_dir`` in the config, else ``~/.local/share/acquaint-assets``; never inside the data root."""
    chosen: Any = path or os.environ.get(ASSETS_DIR_ENVVAR) or _configured_value("assets_dir")
    folder = (
        Path(os.path.abspath(os.path.expanduser(str(chosen))))
        if chosen
        else _xdg_dir("XDG_DATA_HOME", ".local/share", "LOCALAPPDATA") / "acquaint-assets"
    )
    if data_root is not None:
        root = Path(os.path.abspath(data_root))
        if folder == root or root in folder.parents:
            raise AcquaintError(
                f"the asset folder {folder} is inside the data root {root}, which is a git checkout: bytes never go there; choose another `assets_dir`"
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
    if errors or not isinstance(data, Mapping) or not isinstance(data.get("assets"), list):
        return []
    return [dict(e) for e in data["assets"] if isinstance(e, Mapping)]


def list_assets(store: Store, ref: str) -> list[dict]:
    """The manifest entries of an entity (``[]`` when it has none or it does not parse; lint says why)."""
    entity = store[store.find(ref)]
    return _entries(entity.text(MANIFEST))


def blobs_of(store: Store, ref: str) -> set[str]:
    """The blob hashes an entity's manifest names."""
    return {str(e["blob"]) for e in list_assets(store, ref) if e.get("blob")}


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
        variants = entry.get("variants") if isinstance(entry.get("variants"), Mapping) else {}
        if variant not in variants:
            raise AcquaintError(f"asset {asset_id!r} has no variant {variant!r}")
        chosen = {**entry, **dict(variants[variant])}
    digest = chosen.get("blob")
    if not digest:
        return {"entry": chosen, "bytes": None}
    try:
        return {"entry": chosen, "bytes": bytes(blobs[str(digest)])}
    except KeyError:
        raise AcquaintError(
            f"asset {asset_id!r}: the bytes ({str(digest)[:12]}…) are not in this blob store"
        ) from None


def release_blobs(
    store: Store, blobs: MutableMapping[str, bytes], hashes: set[str], *, keep_for: str | None = None
) -> list[str]:
    """Delete from ``blobs`` each of ``hashes`` that no other entity's manifest names; returns those deleted."""
    still = set()
    for key in store:
        if key != keep_for:
            still |= blobs_of(store, key)
    gone = []
    for digest in sorted(hashes - still):
        if digest in blobs:
            del blobs[digest]
            gone.append(digest)
    return gone


# --------------------------------------------------------------------------- lint


def asset_problems(text: str, *, today: str) -> list[tuple[str, str, str]]:
    """``(severity, rule, message)`` for one ``assets/manifest.yaml``: shape, ids, kind, exactly one of blob/url, label, source, dates."""
    data, errors, _ = load_yaml_audited(text)
    if errors:
        return [("error", "unparseable", e) for e in errors]
    if not isinstance(data, Mapping) or not isinstance(data.get("assets"), list):
        return [("error", "assets-shape", "the manifest must be a mapping with an `assets:` list")]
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
            found.append(("error", "assets-shape", f"{where}: id is dotted words like headshot.square"))
        elif name in seen:
            found.append(("error", "assets-duplicate", f"{where}: the id is listed twice"))
        seen.add(name)
        for key in sorted(set(map(str, entry)) - _KEYS):
            found.append(("error", "assets-shape", f"{where}: unknown key {key!r}" if _ID_RE.fullmatch(key) else f"{where}: unknown key"))
        if entry.get("kind") not in KINDS:
            found.append(("error", "assets-shape", f"{where}: kind must be one of {', '.join(KINDS)}"))
        if (entry.get("blob") is None) == (entry.get("url") is None):
            found.append(("error", "assets-shape", f"{where}: give exactly one of blob and url"))
        if entry.get("blob") is not None and not _HASH_RE.fullmatch(str(entry["blob"])):
            found.append(("error", "assets-shape", f"{where}: blob is a sha256 in lowercase hex"))
        if entry.get("label") not in LABELS:
            found.append(("error", "assets-unlabelled", f"{where}: label must be one of {', '.join(LABELS)}"))
        source = entry.get("source")
        if not isinstance(source, str) or "]" in source or "\n" in source or source_problem(f"[source: {source}]"):
            found.append(("error", "assets-unsourced", f"{where} has no usable source (a date alone is not one)"))
        for field in ("recorded", "review_by", "published_at"):
            if entry.get(field) is not None and not is_iso_date(str(entry[field])):
                found.append(("error", "assets-date", f"{where}: {field} must be YYYY-MM-DD"))
        if entry.get("recorded") is None:
            found.append(("error", "assets-date", f"{where} has no recorded date"))
        if entry.get("status") is not None and entry["status"] not in STATUSES:
            found.append(("error", "assets-shape", f"{where}: status must be one of {', '.join(STATUSES)}"))
        review = entry.get("review_by")
        if review is not None and is_iso_date(str(review)) and str(review) < today:
            found.append(("warning", "assets-review", f"{where} was due for review on {review}"))
    return found


def binary_files(names: list[str]) -> list[str]:
    """The entries of ``names`` (file names inside an entity folder) that look like binaries."""
    return [n for n in names if Path(n).suffix.lower() in _BINARY_SUFFIXES]
