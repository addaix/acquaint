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
from typing import Any

from acquaint.asks import ledger_lock
from acquaint.lookup import USABLE_STATUSES, identity_status, normalise_handle
from acquaint.records import dump_yaml, load_yaml, load_yaml_audited, source_kind
from acquaint.store import UNREADABLE, AcquaintError, Entity, Store

__all__ = [
    "CONTRIBUTOR_FILE",
    "LEVELS",
    "UNKNOWN",
    "covered",
    "handles_of",
    "read_level",
    "set_level",
    "uncover",
]

CONTRIBUTOR_FILE = "contributor.yaml"
#: What the operator can say, most known first.
LEVELS = ("trusted", "known")
#: The level of anyone else. Setting it takes the level away.
UNKNOWN = "unknown"
_HEADER = "# Set by the operator with `acquaint trust-set`. It lowers no check.\n"


def read_level(text: str) -> dict[str, Any]:
    """``{level, covers, recorded, problem}`` of a ``contributor.yaml``; :data:`UNKNOWN` with
    the ``problem`` when it does not say a level the operator set."""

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
    if level not in LEVELS:
        return unknown(f"trust is {level!r}; use one of {', '.join(LEVELS)}")
    if source_kind(str(data.get("source") or "")) != "operator":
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
            return str(
                identity.get("evidence") or identity.get("source") or "unrecorded"
            )
    return "unrecorded"


_IDENTITIES = "identities.yaml"

#: The keys that say whose handle one is: one that is there twice is read as its last.
_DECISIVE = ("identities", "platform", "value", "status")


def unread_identities(entity: Entity) -> list[str]:
    """What of an entity's ``identities.yaml`` cannot be read: handles may be missing."""
    text = entity.text(_IDENTITIES)
    if not text.strip():
        return []
    data, errors, odd_keys = load_yaml_audited(text)
    found = data.get("identities") if isinstance(data, dict) else data
    if UNREADABLE in text:
        errors = [*errors, "not valid UTF-8"]
    elif not errors:
        errors = [
            f"it says {key!r} twice in one place"
            for kind, key in odd_keys
            if kind == "duplicate" and key in _DECISIVE
        ]
        if data and isinstance(data, dict) and "identities" not in data:
            errors.append("it has no 'identities'")
        elif found and not isinstance(found, list):
            errors.append("'identities' should be a list")
        elif found and not all(isinstance(item, dict) for item in found):
            errors.append("an entry is not a mapping")
    return [f"{_IDENTITIES}: {error}" for error in errors]


def covered(found: dict[str, Any], platform: Any, value: Any) -> bool:
    """Whether the level ``found`` (:func:`read_level`) was set for this handle."""
    return _handle(platform, value) in found["covers"]


def uncover(entity: Entity, platform: Any, value: Any) -> None:
    """Take a handle off the list the person's level was set for, as it is recorded (again).

    It only ever lowers what a handle reads as, so whoever records a handle may do it. A
    level that cannot be read is refused: mended later, it would cover the handle."""
    if CONTRIBUTOR_FILE not in entity:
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
    if entity.kind != "person":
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
            if handle not in said["covers"]
        ],
    }
