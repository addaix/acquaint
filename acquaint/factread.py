"""Reading one fact for an audience: the label is enforced by code here, not by asking the model to be discreet (#40).

:func:`read_fact` answers for one field of an entity's ``facts.yaml``, given the least
clearance among the readers of whatever is being written (computed by
:func:`acquaint.brief.audience_clearance`; an unknown audience is public, so ``clear``):

- A **seal** (a reader the record is sealed from) refuses every label.
- ``clear`` otherwise always returns.
- ``green`` returns for a clearance of ``green`` or better (an audience at ``involved`` or above).
- ``amber`` returns with a ``purpose`` and a clearance of ``amber`` or better.
- ``confirmed_by_operator`` (the operator's own word for this read, a CLI flag no MCP client
  can pass) stands in for the clearance of ``green`` and ``amber``, never for the purpose.
- ``red`` returns only to a caller listed in ``red_callers`` and never when the text is
  ``outgoing`` (the default: fail closed).

``amber`` and ``red`` reads, granted or refused (and probes of such a field that is not
current), add one line to the entity's ``reads.jsonl``: when, caller, field, purpose,
audience, clearance, confirmation, result. Never the value; one read is one line.

:func:`leaked_facts` is the gate's half: which ``amber`` and ``red`` facts have their
literal value in a draft though the audience may not have them. It reads the raw file, so a
fact that is expired, proposed, unsourced or in a file with an error is still guarded.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Collection, Mapping
from datetime import date, datetime, timezone
from typing import Any

from acquaint.disclosure import may_see
from acquaint.facts import FACTS_FILE, current_facts, facts
from acquaint.records import load_yaml_audited
from acquaint.store import Entity, Store
from acquaint.trust import LABELS, is_iso_date

__all__ = ["READS_FILE", "leaked_facts", "read_fact"]

READS_FILE = "reads.jsonl"
#: The labels whose reads are logged.
LOGGED_LABELS = ("amber", "red")
#: Longest purpose and caller kept in the read log.
_MAX_PURPOSE, _MAX_CALLER = 500, 200
#: Values shorter than this are not scanned for in drafts, unless the fact is ``red``.
_MIN_SCANNED = 4


def _log(store: Store, key: str, **row: Any) -> None:
    row = {"when": datetime.now(timezone.utc).isoformat(timespec="seconds"), **row}
    # ensure_ascii: U+2028 and friends must not turn one row into two lines
    store.append_text(key, READS_FILE, json.dumps(row, ensure_ascii=True) + "\n")


def _refuse(label: str, ceiling: str, why: str, unlock: str) -> dict[str, Any]:
    return {
        "ok": False,
        "refused": f"{label}; {why} (audience is {ceiling})",
        "unlock": unlock,
    }


def read_fact(
    store: Store,
    ref: str,
    field: str,
    *,
    least_clearance: str = "clear",
    ceiling: str = "world-readable",
    sealed: bool = False,
    purpose: str = "",
    caller: str = "",
    confirmed_by_operator: bool = False,
    red_callers: Collection[str] = (),
    outgoing: bool = True,
    today: str | None = None,
) -> dict[str, Any]:
    """``{ok: True, value, label, source, recorded, stale?}`` or ``{ok: False, refused, unlock}`` (or ``missing``) for one fact of the entity at store key or ref ``ref``."""
    today = today or date.today().isoformat()
    key = store.find(ref)
    entity = store[key]
    every = facts(entity)
    name = next((n for n in every if n.lower() == field.strip().lower()), None)
    if name is None:
        return {
            "ok": False,
            "missing": True,
            "refused": f"{entity.slug} has no fact named {field!r}",
        }
    purpose, caller = purpose.strip()[:_MAX_PURPOSE], caller.strip()[:_MAX_CALLER]

    def log(label: str, result: str) -> None:
        if label in LOGGED_LABELS:
            _log(
                store,
                key,
                caller=caller or "(unnamed)",
                field=name,
                purpose=purpose,
                audience=ceiling,
                clearance=least_clearance,
                confirmed_by_operator=bool(confirmed_by_operator),
                result=result,
            )

    fact = current_facts(entity, today).get(name)
    if fact is None:
        raw_label = every[name].get("label")
        log(
            raw_label if raw_label in LABELS else "red", "refused"
        )  # a probe of a guarded field leaves a trace
        return {
            "ok": False,
            "refused": f"{name} is not current, not valid today, or fails its lint",
            "unlock": "fix or confirm the fact in facts.yaml (acquaint lint)",
        }
    label = fact["label"] if fact.get("label") in LABELS else "red"  # fail closed

    def settle(answer: dict[str, Any]) -> dict[str, Any]:
        log(
            label,
            "ok"
            if answer["ok"]
            else "pointer"
            if answer.get("pointer_read")
            else "refused",
        )
        answer.pop("pointer_read", None)
        return answer

    if sealed:
        return settle(
            _refuse(
                label,
                ceiling,
                "the record is sealed from a reader of this audience",
                "the operator lifts the seal",
            )
        )
    if label == "red":
        if not (bool(caller) and caller in set(red_callers) and not outgoing):
            return settle(
                _refuse(
                    label,
                    ceiling,
                    "a red fact is read only by a listed caller, and never for an outgoing text",
                    "the operator reads it on their own surface",
                )
            )
    elif label == "amber" and not purpose:
        return settle(
            _refuse(
                label,
                ceiling,
                "an amber fact needs a purpose",
                "give --purpose saying why it is needed",
            )
        )
    elif label in ("green", "amber") and not (
        confirmed_by_operator or may_see(least_clearance, label)
    ):
        return settle(
            _refuse(
                label,
                ceiling,
                "the audience may not see it",
                "an audience cleared for it, or the operator's own confirmation of this read",
            )
        )

    if fact.get("pointer") is not None:
        # never stored: what may be handed over is the reference, to be resolved on the operator's own surface
        answer = {
            "ok": False,
            "pointer": fact["pointer"],
            "label": label,
            "note": "resolved only on the operator's own surface; this tool never holds the value",
            "pointer_read": True,
        }
        return settle(answer)

    answer: dict[str, Any] = {
        "ok": True,
        "value": fact.get("value"),
        "label": label,
        "source": fact.get("source"),
        "recorded": str(fact.get("recorded")),
    }
    review = fact.get("review_by")
    if review is not None and is_iso_date(str(review)) and str(review) < today:
        answer["stale"] = True
    return settle(answer)


# ------------------------------------------------------------------------- the gate


def _squash(text: str) -> str:
    """NFKC, no format characters, case-folded, whitespace as one space."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return " ".join(text.casefold().split())


def _digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def _in_text(value: str, flat: str, digits_text: str) -> bool:
    """Whether ``value`` is written out in the draft: as it is, or, for a number, in any formatting."""
    value = _squash(value)
    if value and re.search(rf"(?<![^\W_]){re.escape(value)}(?![^\W_])", flat):
        return True
    wanted = _digits(value)
    letters = sum(c.isalpha() for c in value)
    if (
        len(wanted) >= 6 and letters <= 2
    ):  # a number (a phone, an account): ignore its formatting
        return re.search(rf"(?<!\d){re.escape(wanted)}(?!\d)", digits_text) is not None
    return False


def _raw_facts(entity: Entity) -> tuple[dict[str, dict], bool]:
    """``(facts by name whatever their status, parsed)`` read straight from the file."""
    data, errors, _ = load_yaml_audited(entity.text(FACTS_FILE))
    listed = data.get("facts") if isinstance(data, Mapping) else None
    if errors or not isinstance(listed, Mapping):
        return {}, False
    return {str(n): dict(f) for n, f in listed.items() if isinstance(f, Mapping)}, True


def leaked_facts(
    store: Store, text: str, *, least_clearance: str = "clear", today: str | None = None
) -> list[dict[str, str]]:
    """``[{"entity", "field", "label"}]`` for each ``amber`` (above ``least_clearance``) or ``red`` fact whose value is written out in ``text``, in any formatting; never the value.

    Every fact in the file counts, whatever its status, dates or lint; an unknown label is
    read as red; a ``facts.yaml`` that cannot be parsed is reported as a red finding on its
    entity (the gate cannot say it is clean).
    """
    flat = _squash(text)
    digits_text = _digits_spaced(text)
    found: list[dict[str, str]] = []
    for key in store:
        entity = Entity(store, key)
        if FACTS_FILE not in entity:
            continue
        try:
            raw, parsed = _raw_facts(entity)
        except Exception:  # noqa: BLE001 - reported below, never skipped silently
            raw, parsed = {}, False
        if not parsed:
            found.append(
                {
                    "entity": entity.ref,
                    "field": "(facts.yaml cannot be read)",
                    "label": "red",
                }
            )
            continue
        for name, fact in raw.items():
            label = fact.get("label") if fact.get("label") in LABELS else "red"
            if label in ("clear", "green") or (
                label == "amber" and may_see(least_clearance, "amber")
            ):
                continue
            value = fact.get("value")
            pointer = fact.get("pointer")
            if (
                isinstance(pointer, str)
                and pointer
                and _in_text(pointer, flat, digits_text)
            ):
                # a pasted reference names the secret and where it is kept: reported as such
                found.append(
                    {
                        "entity": entity.ref,
                        "field": name,
                        "label": label,
                        "kind": "pointer",
                    }
                )
            for item in value if isinstance(value, list) else [value]:
                shown = "" if item is None else str(item)
                if (
                    len(shown.strip()) >= _MIN_SCANNED
                    or (label == "red" and shown.strip())
                ) and _in_text(shown, flat, digits_text):
                    found.append({"entity": entity.ref, "field": name, "label": label})
                    break
    return found


def _digits_spaced(text: str) -> str:
    """The draft with every run of digits and the separators between them joined, other characters kept as breaks."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return re.sub(r"(?<=\d)[\s\-.()+/]+(?=\d)", "", text)
