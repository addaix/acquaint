"""How far a person's contributions are known: one level the operator set, read by handle.

A tool that triages issues and pull requests from outside asks this of an author's handle
(``github:octocat``). The level says how a triage may weigh an item; it lowers no check: a
screen for hostile input runs on a trusted person's contribution as on a stranger's.

It is not a disclosure tier (:mod:`acquaint.trust`): what somebody may be *told* and how
their *contributions* are weighed are set apart, and neither changes the other.

``contributor.yaml`` beside a person's entry file, written by ``acquaint trust-set`` only::

    trust: trusted            # or known; no file: unknown
    covers: [github:octocat]  # their usable handles when it was set
    recorded: '2026-01-31'
    source: operator

``covers`` is the guard. Handles are recorded by agents too, so one added after the
operator set the level does not inherit it: it reads as unknown until the operator sets
the level again and sees it in the list. That holds for a handle that was covered, was
removed or made inactive, and is recorded again (a freed login can have a new owner):
recording it takes it off the list (:func:`uncover`). Anything unreadable or unsourced is
unknown.

>>> text = "trust: trusted\\ncovers: [github:octocat]\\nsource: operator\\n"
>>> read_level(text), read_level(text)["covers"]
({'level': 'trusted', 'covers': ['github:octocat'], 'recorded': None, 'problem': None}, ['github:octocat'])
>>> read_level("trust: admin\\nsource: operator\\n")["problem"]
"trust is 'admin'; use one of trusted, known"
"""

from __future__ import annotations

from datetime import date
from typing import Any, NamedTuple

from acquaint.asks import ledger_lock
from acquaint.lookup import USABLE_STATUSES, identity_status, normalise_handle
from acquaint.records import (
    dump_yaml,
    load_yaml,
    load_yaml_audited,
    rows_read_wrong,
    source_kind,
)
from acquaint.store import ENTRY_FILE, UNREADABLE, AcquaintError, Entity, Store

__all__ = [
    "CONTRIBUTOR_FILE",
    "LEVELS",
    "UNKNOWN",
    "covered",
    "handles_of",
    "read_level",
    "set_level",
    "uncover",
    "unread_identities",
    "unseen_identities",
]

CONTRIBUTOR_FILE = "contributor.yaml"
#: What the operator can say, most known first.
LEVELS = ("trusted", "known")
#: The level of anyone else. Setting it takes the level away.
UNKNOWN = "unknown"
_PERSON = "person"
_HEADER = "# Set by the operator with `acquaint trust-set`. It lowers no check.\n"


def read_level(text: str) -> dict[str, Any]:
    """``{level, covers, recorded, problem}`` of a ``contributor.yaml``; :data:`UNKNOWN` with
    the ``problem`` when it does not say a level the operator set. ``trust: unknown`` is no
    problem: it reads as no level, with the handles it may still list."""

    def unknown(problem: str | None) -> dict[str, Any]:
        return {"level": UNKNOWN, "covers": [], "recorded": None, "problem": problem}

    if not text.strip():
        return unknown(None)
    data, errors, odd_keys = load_yaml_audited(text)
    if errors or UNREADABLE in text:
        return unknown((errors or ["not valid UTF-8"])[0])
    if twice := [key for kind, key in odd_keys if kind == "duplicate"]:
        return unknown(f"it says {twice[0]!r} twice")
    if not isinstance(data, dict):
        return unknown("it should be a mapping with 'trust', 'covers' and 'source'")
    level, covers = data.get("trust"), data.get("covers")
    if level == UNKNOWN and covers is None:
        return unknown(None)  # written by hand: no level, and no handle to take off it
    if level not in (*LEVELS, UNKNOWN):
        return unknown(f"trust is {level!r}; use one of {', '.join(LEVELS)}")
    if level != UNKNOWN and source_kind(str(data.get("source") or "")) != "operator":
        return unknown(
            f"source is {data.get('source')!r}; only the operator sets a level"
        )
    if not isinstance(covers, list) or not all(isinstance(h, str) for h in covers):
        return unknown("covers should list the handles it was set for")
    recorded = data.get("recorded")
    return {
        "level": level,
        "covers": covers,
        "recorded": None if recorded is None else str(recorded),
        "problem": None,
    }


def _handle(platform: Any, value: Any) -> str:
    platform = str(platform or "").strip().lower()
    return f"{platform}:{normalise_handle(platform, str(value or ''))}"


def handles_of(entity: Entity) -> list[str]:
    """The person's usable handles (``platform:value``, as they are compared), each once."""
    return list(
        dict.fromkeys(
            _handle(i.get("platform"), i.get("value"))
            for i in entity.identities
            if i.get("platform")
            and i.get("value")
            and identity_status(i) in USABLE_STATUSES
        )
    )


def evidence_of(entity: Entity, handle: str) -> str:
    """What shows that a usable handle is the person's, as it was recorded."""
    for identity in entity.identities:
        if (
            _handle(identity.get("platform"), identity.get("value")) == handle
            and identity_status(identity) in USABLE_STATUSES
        ):
            return str(identity.get("evidence") or identity.get("source") or "unrecorded")
    return "unrecorded"


_IDENTITIES = "identities.yaml"
_ROWS = "identities"
#: The keys of an entry that say whose handle it is; nothing else in it can hide one.
_DECISIVE = ("platform", "value", "status")
#: The one key a file without entries may have and still hold no handle.
_SCHEMA = "schema"


class _Doubt(NamedTuple):
    """What is wrong in an ``identities.yaml``, and whether a value written there may not be read at all."""

    message: str
    loses_value: bool = True


def _misread(entry: Any) -> list[_Doubt]:
    """Why an entry of ``identities.yaml`` may not say the handle that was written there.

    >>> _misread({"platform": "github", "value": 7, "note": "a \ufffd"})
    []
    >>> [doubt.message for doubt in _misread({"platform": "github", "Value": "octocat"})]
    ["'Value' is not a key that is read", "an entry has no 'value'"]
    """
    if not isinstance(entry, dict):
        return [_Doubt("an entry is not a mapping")]
    found = _misspelt(entry, _DECISIVE)
    for key in ("platform", "value"):
        if entry.get(key) is None or not str(entry[key]).strip():
            # an empty value loses nothing that was written
            found.append(
                _Doubt(f"an entry has no {key!r}", key == "value" and key not in entry)
            )
    for key in _DECISIVE:
        given = entry.get(key)
        # bool is an int: `value: no` is read as False
        if isinstance(given, (bool, float, list, dict)):
            wrong = "text; quote it"
        elif UNREADABLE in str(given):
            wrong = "valid UTF-8"
        else:
            continue
        found.append(_Doubt(f"the {key} of an entry is not {wrong}", key == "value"))
    return found


def _misspelt(mapping: dict, names: tuple[str, ...]) -> list[_Doubt]:
    """The keys nobody reads that stand for one of ``names``: another case, spaces, a byte that was lost."""
    return [
        _Doubt(
            f"{key!r} is not a key that is read",
            key.strip().lower() not in ("platform", "status"),
        )
        for key in mapping
        if key not in names and (key.strip().lower() in names or UNREADABLE in key)
    ]


def unread_identities(entity: Entity, *, lost_only: bool = False) -> list[str]:
    """What of an entity's ``identities.yaml`` cannot be read: handles may be missing, or read wrong.

    Only what says whose handle one is counts: a note that is damaged, or there twice,
    hides nobody. ``lost_only`` leaves out what is wrong with a platform or a status: the
    value beside it is read all the same.
    """
    text = entity.text(_IDENTITIES)
    if not text and _IDENTITIES in entity.store.lost_files(entity.key):
        return [f"{_IDENTITIES}: it is a link to a file that is not there"]
    doubts = [d.message for d in _unread(text) if d.loses_value or not lost_only]
    return [f"{_IDENTITIES}: {message}" for message in dict.fromkeys(doubts)]


def _unread(text: str) -> list[_Doubt]:
    data, errors, odd_keys = load_yaml_audited(text)
    if errors or not data:
        return [_Doubt(error) for error in errors]
    found, entries = [], data
    if isinstance(data, dict):
        found = _misspelt(data, (_ROWS,))
        if _ROWS not in data and not found and set(data) - {_SCHEMA}:
            found.append(_Doubt(f"it has no {_ROWS!r}"))
        entries = data.get(_ROWS) or []
    if not isinstance(entries, list):
        return [*found, _Doubt(f"{_ROWS!r} should be a list")]
    numbers = any(
        isinstance(entry, dict) and isinstance(entry.get(key), int)
        for entry in entries
        for key in _DECISIVE
    )
    if odd_keys or numbers or "<<" in text:  # else it is read as it was written
        found += [
            _Doubt(message, key not in ("platform", "status"))
            for key, message in rows_read_wrong(text, _ROWS, _DECISIVE)
            if key in (_ROWS, "<<", *_DECISIVE)
        ]
    return found + [doubt for entry in entries for doubt in _misread(entry)]


def unseen_identities(store: Store) -> list[str]:
    """What is wrong with each folder that has handles and is not a record the store lists: whoever it is about is an owner nobody sees."""

    def may_have_handles(path: str) -> bool:
        try:
            text = store.files[path]
        except (KeyError, OSError):  # a link to nothing
            return True
        data = load_yaml(text)[0]
        entries = data.get(_ROWS) if isinstance(data, dict) else data
        return bool(entries or _unread(text))

    return [
        f"{path}: its folder is not a record (its name is no id, or it has no {ENTRY_FILE})"
        for path in store.unlisted(_IDENTITIES)
        if may_have_handles(path)
    ]


def covered(found: dict[str, Any], platform: Any, value: Any) -> bool:
    """Whether the level ``found`` (:func:`read_level`) was set for this handle."""
    return _handle(platform, value) in found["covers"]


def uncover(entity: Entity, platform: Any, value: Any) -> None:
    """Take a handle off the list the person's level was set for, as it is recorded (again).

    It only ever lowers what a handle reads as, so whoever records a handle may do it. A
    level that cannot be read is refused: mended later, it would cover the handle. Only a
    person has a level: the file beside any other record is read by nobody."""
    if entity.kind != _PERSON or CONTRIBUTOR_FILE not in entity:
        return
    with ledger_lock(entity, CONTRIBUTOR_FILE):
        text = entity.text(CONTRIBUTOR_FILE)
        found = read_level(text)
        if found["problem"]:
            raise AcquaintError(
                f"{entity.key}/{CONTRIBUTOR_FILE} cannot be read ({found['problem']}), so a "
                f"handle cannot be taken off it; fix it, or remove it with "
                f"acquaint trust-set {entity.slug} {UNKNOWN}"
            )
        if covered(found, platform, value):
            kept = [h for h in found["covers"] if h != _handle(platform, value)]
            entity[CONTRIBUTOR_FILE] = _HEADER + dump_yaml(
                {**load_yaml(text)[0], "covers": kept}
            )


def set_level(
    store: Store, key: str, level: str, *, today: str | None = None
) -> dict[str, Any]:
    """Write ``level`` for the person at ``key``, for the usable handles they have now;
    :data:`UNKNOWN` removes it. The operator's act: nothing calls this on its own."""
    entity = store[key]
    if entity.kind != _PERSON:
        raise AcquaintError(f"{entity.ref} is not a person; only a person has a level")
    if level not in (*LEVELS, UNKNOWN):
        raise AcquaintError(
            f"the level is one of {', '.join((*LEVELS, UNKNOWN))}; got {level!r}"
        )
    with ledger_lock(entity, CONTRIBUTOR_FILE):
        said = read_level(entity.text(CONTRIBUTOR_FILE))
        before = said["level"]
        if problems := unread_identities(entity):
            if level != UNKNOWN:
                raise AcquaintError(f"{entity.key}/{problems[0]}; fix it first")
        handles = handles_of(entity)
        if level == UNKNOWN:
            handles = []
            if CONTRIBUTOR_FILE in entity:
                del entity[CONTRIBUTOR_FILE]
        elif not handles:
            raise AcquaintError(
                f"{entity.ref} has no usable handle, so no contribution could be told to be "
                f"theirs; record one first (acquaint remember {entity.slug} "
                "'github:<login>' --kind identity --source ...)"
            )
        else:
            entity[CONTRIBUTOR_FILE] = _HEADER + dump_yaml(
                {
                    "trust": level,
                    "covers": handles,
                    "recorded": today or date.today().isoformat(),
                    "source": "operator",
                }
            )
    return {
        "id": entity.slug,
        "level": level,
        "previous": before,
        "covers": handles,
        "newly_covered": [
            {"handle": handle, "evidence": evidence_of(entity, handle)}
            for handle in handles
            if before == UNKNOWN or handle not in said["covers"]
        ],
    }
