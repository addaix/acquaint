"""Reading one fact for an audience: the label is enforced by code here, not by asking the model to be discreet (#40).

:func:`read_fact` answers for one field of an entity's ``facts.yaml``, given the least
clearance among the readers of whatever is being written (computed by
:func:`acquaint.brief.audience_clearance`; an unknown audience is public, so ``clear``):

- ``clear`` always returns.
- ``green`` returns for a clearance of ``green`` or better (an audience at ``involved`` or above).
- ``amber`` returns with a ``purpose`` and a clearance of ``amber`` or better, or with a
  ``purpose`` and ``confirmed_by_operator`` (the operator's own word for this read).
- ``red`` returns only to a caller listed in ``red_callers`` and never when the text is
  ``outgoing`` (the default: fail closed).

``amber`` and ``red`` reads, granted or refused, add one line to the entity's
``reads.jsonl`` (``when, caller, field, purpose, audience, result``): never the value.

:func:`leaked_facts` is the gate's half: which facts' literal values appear in a draft
though the audience may not have them (the finding names the field, never repeats the value).
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from datetime import date, datetime, timezone
from typing import Any

from acquaint.disclosure import may_see
from acquaint.facts import current_facts, facts
from acquaint.store import Entity, Store
from acquaint.trust import LABELS, is_iso_date

__all__ = ["READS_FILE", "leaked_facts", "read_fact"]

READS_FILE = "reads.jsonl"
#: The labels whose reads are logged.
LOGGED_LABELS = ("amber", "red")


def _log(
    store: Store, key: str, *, caller: str, field: str, purpose: str, audience: str, result: str
) -> None:
    row = {
        "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "caller": caller,
        "field": field,
        "purpose": purpose,
        "audience": audience,
        "result": result,
    }
    store.append_text(key, READS_FILE, json.dumps(row, ensure_ascii=False) + "\n")


def _refuse(label: str, ceiling: str, why: str, unlock: str) -> dict[str, Any]:
    return {"ok": False, "refused": f"{label}; {why} (audience is {ceiling})", "unlock": unlock}


def read_fact(
    store: Store,
    ref: str,
    field: str,
    *,
    least_clearance: str = "clear",
    ceiling: str = "world-readable",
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
    name = next((n for n in facts(entity) if n.lower() == field.strip().lower()), None)
    if name is None:
        return {"ok": False, "missing": True, "refused": f"{entity.slug} has no fact named {field!r}"}
    fact = current_facts(entity, today).get(name)
    if fact is None:
        return {
            "ok": False,
            "refused": f"{name} is not current, not valid today, or fails its lint",
            "unlock": "fix or confirm the fact in facts.yaml (acquaint lint)",
        }
    label = fact["label"] if fact.get("label") in LABELS else "red"  # fail closed
    purpose, caller = purpose.strip(), caller.strip()

    def settle(answer: dict[str, Any]) -> dict[str, Any]:
        if label in LOGGED_LABELS:
            _log(
                store,
                key,
                caller=caller or "(unnamed)",
                field=name,
                purpose=purpose,
                audience=ceiling,
                result="ok" if answer["ok"] else "refused",
            )
        return answer

    if label == "red":
        allowed = bool(caller) and caller in set(red_callers) and not outgoing
        if not allowed:
            return settle(
                _refuse(
                    label,
                    ceiling,
                    "a red fact is read only by a listed caller, and never for an outgoing text",
                    "the operator reads it on their own surface",
                )
            )
    elif label == "amber" and not confirmed_by_operator:
        if not purpose:
            return settle(
                _refuse(label, ceiling, "an amber fact needs a purpose", "give --purpose saying why it is needed")
            )
        if not may_see(least_clearance, "amber"):
            return settle(
                _refuse(
                    label,
                    ceiling,
                    "the audience may not see it",
                    "an audience at `open`, or the operator's own confirmation of this read",
                )
            )
    elif label != "amber" and not may_see(least_clearance, label):
        return settle(
            _refuse(label, ceiling, "the audience may not see it", f"an audience cleared for {label}")
        )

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


def leaked_facts(
    store: Store, text: str, *, least_clearance: str = "clear", today: str | None = None
) -> list[dict[str, str]]:
    """``[{"entity", "field", "label"}]`` for each fact whose literal value is in ``text`` though a reader at ``least_clearance`` may not have it (red: always); never the value."""
    today = today or date.today().isoformat()
    found: list[dict[str, str]] = []
    flat = " ".join(text.split())
    for key in store:
        entity = Entity(store, key)
        try:
            current = current_facts(entity, today)
        except Exception:  # noqa: BLE001 - one unreadable record must not stop the gate
            continue
        for name, fact in current.items():
            label = fact.get("label") if fact.get("label") in LABELS else "red"
            if label != "red" and may_see(least_clearance, label):
                continue
            items = fact["value"] if isinstance(fact["value"], list) else [fact["value"]]
            for item in items:
                value = " ".join(str(item).split())
                if len(value) >= 4 and re.search(
                    rf"(?<!\w){re.escape(value)}(?!\w)", flat, re.I
                ):
                    found.append({"entity": entity.ref, "field": name, "label": label})
                    break
    return found
