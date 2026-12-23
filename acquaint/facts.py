"""Facts: the small exact things agents keep asking for, as a typed file on the record they belong to.

An optional ``facts.yaml`` in any entity folder holds one current value per field, each
with the disclosure label acquaint already uses, its source and its dates:

.. code-block:: yaml

    schema: acquaint/facts/v1
    facts:
      name.full: {value: "Ada Lovelace", label: clear, source: "self: \\"I write it Ada Lovelace\\"", recorded: 2026-11-09}
      titles.current:
        value: "Analyst"
        label: clear
        source: https://example.org/about
        recorded: 2026-11-09
        valid_from: 2023-01-01
        review_by: 2027-05-09
        status: current            # current | proposed | conflicting
        supersedes: titles.current@2025-02-01
    to_confirm: ["inferred time zone"]   # inferred items awaiting the operator

Field names follow JSContact (RFC 9553) where one exists (``name.full``, ``titles.*``,
``speakToAs.pronouns``, ...), so vCard or schema.org exports are mappings later. ``label``
is one of :data:`acquaint.trust.LABELS`. A ``source`` follows the rules of a preference
line (:func:`acquaint.records.source_problem`): a date alone is not a source.

What reads them: :func:`facts_problems` (``lint``), :func:`brief_lines` (the brief's
"Facts" block: ``clear`` facts that are current, never ``amber`` or ``red``) and
:func:`fact_value` (``who <id> -f name.full``, ``clear`` only: a fact with a stricter label
is refused, since ``who`` knows nothing about its reader). A fact that fails its own lint, is
duplicated, is not ``current`` or is outside its ``valid_from``/``valid_to`` is never shown.

``facts-held.yaml`` beside it holds facts of the same shape that are held back (``green``,
``amber`` or ``red``): no tool prints what is in it, to anyone. Two things read it. ``lint``
checks its shape, and says the field at most (:func:`held_problems`); and caller mode
(:mod:`acquaint.callers`) learns from it the names to hide.

>>> facts_problems("schema: acquaint/facts/v1\\nfacts:\\n  name.full: {value: Ada, label: clear, source: operator, recorded: 2026-11-09}\\n", today="2026-11-10")
[]
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from datetime import date
from typing import Any

from acquaint.records import load_yaml_audited, source_problem
from acquaint.store import Entity
from acquaint.trust import LABELS, is_iso_date

__all__ = [
    "FACTS_FILE",
    "FACTS_HELD_FILE",
    "OPEN_LABELS",
    "SCHEMA",
    "STATUSES",
    "brief_lines",
    "current_facts",
    "fact_value",
    "facts",
    "facts_problems",
    "held_problems",
]

FACTS_FILE = "facts.yaml"
#: Facts held back: read by :func:`held_problems` and by caller mode, printed by nothing.
FACTS_HELD_FILE = "facts-held.yaml"
SCHEMA = "acquaint/facts/v1"
STATUSES = ("current", "proposed", "conflicting")
#: Labels a fact may be read at without knowing who reads it.
OPEN_LABELS = ("clear",)
_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(\.[A-Za-z][A-Za-z0-9]*)*")
_DATE_FIELDS = ("recorded", "valid_from", "valid_to", "review_by")
_FACT_KEYS = frozenset(
    {"value", "pointer", "label", "source", "supersedes", "status", *_DATE_FIELDS}
)
_TOP_KEYS = frozenset({"schema", "facts", "to_confirm"})
_SCALARS = (str, int, float, bool)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _safe_name(name: Any) -> str:
    """A name fit to show in a message: only dotted words, else a placeholder (a key can hold anything, newlines and headings included)."""
    return name if isinstance(name, str) and _NAME_RE.fullmatch(name) else "(an odd name)"


def _file_problems(
    data: Any, key_problems: list[tuple[str, str]]
) -> list[tuple[str, str, str]]:
    """Problems with the file as a whole: shape, schema, keys. A file with any of these shows no fact at all."""
    if not isinstance(data, Mapping):
        return [
            ("error", "facts-shape", "facts.yaml must be a mapping with a `facts:` key")
        ]
    found: list[tuple[str, str, str]] = []
    if data.get("schema") != SCHEMA:
        found.append(("error", "facts-shape", f"schema must be {SCHEMA}"))
    if unknown := set(map(str, data)) - _TOP_KEYS:
        found.append(
            (
                "error",
                "facts-shape",
                f"{len(unknown)} unknown top-level key(s); the keys are {', '.join(sorted(_TOP_KEYS))}",
            )
        )
    if not isinstance(data.get("facts"), Mapping):
        found.append(("error", "facts-shape", "`facts:` must map field names to facts"))
    if "to_confirm" in data and not (
        isinstance(data["to_confirm"], list)
        and all(isinstance(x, str) for x in data["to_confirm"])
    ):
        found.append(("error", "facts-shape", "to_confirm must be a list of text items"))
    for kind, key in key_problems:
        found.append(
            (
                "error",
                "facts-duplicate" if kind == "duplicate" else "facts-shape",
                f"{'a key listed twice' if kind == 'duplicate' else 'a key that is not text'}: {_safe_name(key)}; keep one, and move an old value under `supersedes` or delete it",
            )
        )
    names = [
        str(n).lower()
        for n in (data.get("facts") or {})
        if isinstance(data.get("facts"), Mapping)
    ]
    for name in sorted({n for n in names if names.count(n) > 1}):
        found.append(
            (
                "error",
                "facts-duplicate",
                f"names that differ only by case: {_safe_name(name)}",
            )
        )
    return found


#: Schemes of a reference to a secret held elsewhere; after it, only path characters (no ``@``, ``?``, ``#``, ``:``), so a credential cannot ride in a pointer.
POINTER_SCHEMES = ("secret", "op", "keychain", "pass", "bw", "vault", "env")
_POINTER_RE = re.compile(rf"(?:{'|'.join(POINTER_SCHEMES)}):(?://)?[A-Za-z0-9._~/%-]+")
_MAX_POINTER = 200


def _pointer_problem(pointer: Any) -> str | None:
    """A pointer is one short reference with a known scheme (``secret:ada/token``, ``op://vault/item/field``), never the secret itself."""
    if (
        not isinstance(pointer, str)
        or len(pointer) > _MAX_POINTER
        or not _POINTER_RE.fullmatch(pointer)
    ):
        return f"pointer must be one reference like secret:name or op://vault/item (schemes: {', '.join(POINTER_SCHEMES)}; letters, digits and . _ ~ / % - only; at most {_MAX_POINTER} characters)"
    return None


def _value_problem(value: Any) -> str | None:
    items = value if isinstance(value, list) else [value]
    if value in (None, "", []) or not all(
        isinstance(i, _SCALARS) and str(i).strip() for i in items
    ):
        return "value must be text, a number, or a list of them"
    if any(_CONTROL_RE.search(str(i)) for i in items):
        return "value must be one line, with no control characters"
    return None


def _fact_problems(name: str, fact: Any) -> list[tuple[str, str, str]]:
    """``(severity, rule, message)`` for one fact; a message names the field, never echoes what was written in it."""
    where = f"fact {name}"
    if not _NAME_RE.fullmatch(name):
        return [
            ("error", "facts-shape", "a field name is dotted words like titles.current")
        ]
    if not isinstance(fact, Mapping):
        return [
            (
                "error",
                "facts-shape",
                f"{where} must be a mapping with value, label, source, recorded",
            )
        ]
    found: list[tuple[str, str, str]] = []
    for key in sorted(set(map(str, fact)) - _FACT_KEYS):
        found.append(
            (
                "error",
                "facts-shape",
                f"{where}: unknown key {key!r} (a typo hides a field from the checks)"
                if _NAME_RE.fullmatch(key)
                else f"{where}: unknown key",
            )
        )
    if (fact.get("value") is None) == (fact.get("pointer") is None):
        found.append(
            (
                "error",
                "facts-shape",
                f"{where}: give exactly one of value and pointer (a pointer names a secret that is never stored here)",
            )
        )
    elif fact.get("pointer") is not None:
        if problem := _pointer_problem(fact["pointer"]):
            found.append(("error", "facts-shape", f"{where}: {problem}"))
        if fact.get("label") == "clear":
            found.append(
                (
                    "error",
                    "facts-label",
                    f"{where}: a field that is never stored is not `clear`",
                )
            )
    elif problem := _value_problem(fact.get("value")):
        found.append(("error", "facts-shape", f"{where}: {problem}"))
    if fact.get("label") not in LABELS:
        found.append(
            ("error", "facts-label", f"{where}: label must be one of {', '.join(LABELS)}")
        )
    source = fact.get("source")
    if (
        not isinstance(source, str)
        or "]" in source
        or "\n" in source
        or source_problem(f"[source: {source}]")
    ):
        found.append(
            (
                "error",
                "facts-unsourced",
                f"{where} has no usable source (a date alone is not one)",
            )
        )
    for field in _DATE_FIELDS:
        if fact.get(field) is not None and not is_iso_date(str(fact[field])):
            found.append(("error", "facts-date", f"{where}: {field} must be YYYY-MM-DD"))
    if fact.get("recorded") is None:
        found.append(("error", "facts-date", f"{where} has no recorded date"))
    if fact.get("status") is not None and fact["status"] not in STATUSES:
        found.append(
            (
                "error",
                "facts-shape",
                f"{where}: status must be one of {', '.join(STATUSES)}",
            )
        )
    return found


def facts_problems(text: str, *, today: str) -> list[tuple[str, str, str]]:
    """``(severity, rule, message)`` for one ``facts.yaml``: shape, label, source, dates, repeated keys, a passed ``review_by``. A message never echoes what was written."""
    data, errors, key_problems = load_yaml_audited(text)
    if errors:
        return [("error", "unparseable", e) for e in errors]
    found = _file_problems(data, key_problems)
    listed = data.get("facts") if isinstance(data, Mapping) else None
    for name, fact in listed.items() if isinstance(listed, Mapping) else []:
        found += _fact_problems(str(name), fact)
        review = fact.get("review_by") if isinstance(fact, Mapping) else None
        if (
            _NAME_RE.fullmatch(str(name))
            and review is not None
            and is_iso_date(str(review))
            and str(review) < today
        ):
            found.append(
                ("warning", "facts-review", f"fact {name} was due for review on {review}")
            )
    return found


#: What :func:`held_problems` says of each rule: no word of it comes from the file.
_HELD_SAYS = {
    "unparseable": "it does not parse as YAML",
    "facts-shape": "not in the shape of facts.yaml",
    "facts-duplicate": "something is listed twice",
    "facts-label": f"label must be one of {', '.join(LABELS)}",
    "facts-unsourced": "no usable source (a date alone is not one)",
    "facts-date": "a date is missing or is not YYYY-MM-DD",
    "facts-review": "due for review",
}


def held_problems(text: str, *, today: str) -> list[tuple[str, str, str]]:
    """:func:`facts_problems` for ``facts-held.yaml``, in fixed words: a message says which field at most, never a value, nor a key that may be one (``{value: Ada, Lovelace}``).

    >>> held_problems("schema: acquaint/facts/v1\\nfacts: {name.former: {value: Ada, Lovelace, label: red}}\\n", today="2026-11-10")[0]
    ('error', 'facts-shape', 'fact name.former: not in the shape of facts.yaml')
    """
    data, errors, key_problems = load_yaml_audited(text)
    if errors:
        return [("error", "unparseable", _HELD_SAYS["unparseable"])]
    found = [(s, rule, _HELD_SAYS[rule]) for s, rule, _ in _file_problems(data, key_problems)]  # fmt: skip
    listed = data.get("facts") if isinstance(data, Mapping) else None
    for name, fact in listed.items() if isinstance(listed, Mapping) else []:
        rows = _fact_problems(str(name), fact)
        review = fact.get("review_by") if isinstance(fact, Mapping) else None
        if review is not None and is_iso_date(str(review)) and str(review) < today:
            rows.append(("warning", "facts-review", ""))
        found += [(s, rule, f"fact {_safe_name(name)}: {_HELD_SAYS[rule]}") for s, rule, _ in rows]  # fmt: skip
    return list(dict.fromkeys(found))


def facts(entity: Entity) -> dict[str, dict]:
    """The entity's facts by name; ``{}`` when there is no file, it does not parse, or the file as a whole has an error (lint reports that)."""
    data, errors, key_problems = load_yaml_audited(entity.text(FACTS_FILE))
    if errors or any(sev == "error" for sev, _, _ in _file_problems(data, key_problems)):
        return {}
    return {str(n): dict(f) for n, f in data["facts"].items() if isinstance(f, Mapping)}


def current_facts(entity: Entity, today: str) -> dict[str, dict]:
    """The facts in force, whatever their label: free of lint errors, ``current``, and inside their validity dates; none at all from a file with a file-level error."""
    found = {}
    for name, fact in facts(entity).items():
        if any(sev == "error" for sev, _, _ in _fact_problems(name, fact)):
            continue
        inside = (not fact.get("valid_from") or str(fact["valid_from"]) <= today) and (
            not fact.get("valid_to") or str(fact["valid_to"]) >= today
        )
        if (fact.get("status") or "current") == "current" and inside:
            found[name] = fact
    return found


def _readable(entity: Entity, today: str) -> dict[str, dict]:
    """The facts that may be shown as exact without knowing the reader: those in force whose label is open."""
    return {
        name: fact
        for name, fact in current_facts(entity, today).items()
        if fact.get("label") in OPEN_LABELS and fact.get("pointer") is None
    }


def _render(value: Any) -> str:
    items = value if isinstance(value, list) else [value]
    return " ".join(", ".join(map(str, items)).split())


def brief_lines(
    entity: Entity,
    *,
    max_chars: int,
    today: str | None = None,
    labels: Collection[str] = OPEN_LABELS,
) -> list[str]:
    """``- name: value`` for each readable fact, within ``max_chars`` (the overflow note included); what does not fit is counted, not cut mid-line.

    ``labels`` are the labels shown: ``clear`` unless the caller knows the reader is cleared
    for more (``green``). Never ``amber`` or ``red``, whatever is passed.
    """
    shown = {label for label in labels if label in ("clear", "green")}
    readable = {
        name: fact
        for name, fact in current_facts(entity, today or date.today().isoformat()).items()
        if fact.get("label") in shown and fact.get("pointer") is None
    }
    # the person's own name first: it is what a reader most needs if the budget bites
    ordered = sorted(
        readable.items(),
        key=lambda item: (
            not item[0].startswith("name."),
            item[1].get("label")
            != "clear",  # clear facts first: a budget that bites drops green ones
            item[0],
        ),
    )
    lines = [f"- {name}: {_render(fact['value'])}" for name, fact in ordered]
    note = lambda n: f"- (+{n} more: `acquaint who {entity.slug} -f <name>`)"  # noqa: E731
    kept, used = [], 0
    for index, line in enumerate(lines):
        left = len(lines) - index - 1
        reserve = len(note(left)) + 1 if left else 0
        if used + len(line) + 1 + reserve > max_chars:
            break
        kept.append(line)
        used += len(line) + 1
    dropped = len(lines) - len(kept)
    return [*kept, note(dropped)] if dropped else kept


def fact_value(
    entity: Entity, name: str, *, today: str | None = None
) -> tuple[Any, str | None]:
    """``(value, refusal)`` of a fact by dotted name (any case): the value when it is readable, else ``None`` and why not (``None, None`` when there is no such fact)."""
    every = facts(entity)
    key = next((k for k in every if k.lower() == name.lower()), None)
    if key is None:
        return None, None
    readable = _readable(entity, today or date.today().isoformat())
    if key not in readable:
        return (
            None,
            f"{entity.slug} has a fact of that name, but it is not readable without knowing the reader (or it is not current or valid)",
        )
    return readable[key].get("value"), None
