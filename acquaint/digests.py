"""Digests: what a conversation with an entity said, written up through a watermark.

A digest is one Markdown file per conversation, in the entity's folder
(``people/<id>/digests/<name>.md``, and the same under projects, orgs and groups). Its
frontmatter is the state of the processing, and its body is the notes:

.. code-block:: yaml

    schema: acquaint/digest/v1
    ref: whatsapp:ada-lovelace        # the correspond conversation reference: the SSOT
    archive: correspond               # where the raw messages live (never this store)
    through:                          # the watermark, per scope: processed up to this time
      content: '2026-11-03T19:37:47+01:00'
      style: '2026-06-21T19:27:45+02:00'
    checked: '2026-11-09T08:00:00+01:00'   # when the conversation was last read, even if nothing new was in it
    updated: '2026-11-04'

``checked`` is not ``through``: a channel read on a quiet day has no new message, so
``through`` cannot move, yet the next sweep must know it was looked at (``checked``).
:func:`swept` gives, per channel, the oldest ``checked`` of its digests: "when did we last
read Slack for this entity?" without reading each file.

``through`` answers "from which date and time is this conversation new?": hand it to
``correspond read <ref> --since <through>`` to get what has not been processed. Two scopes
exist because a conversation can be mined for how someone writes (``style``, the
**acquaint-profile** skill) separately from what it said (``content``, the
**acquaint-digest** skill).

The body has five sections: *Orientation* (who is in it, what it is for, its span),
*Takeaways* (decisions, agreements, asks, facts the operator will need), *Themes* (the
recurring subjects, each with where it comes up), *Index* (the conversation cut into
dated sections so an agent can go straight to one) and *Open threads* (what is waiting on
whom). Every item in those sections carries an anchor, ``[at: <ISO time>]`` (a message time
in the archive: ``rg -n '^2026-07-03T14:02' <transcript>``) or a ``[source: …]``; the
messages themselves stay in the archive, never here (``POLICY.md``: no whole message
bodies).

>>> digest_name("whatsapp:ada-lovelace"), digest_name("github:example/demo#12")
('digests/whatsapp-ada-lovelace.md', 'digests/github-example-demo-12.md')
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from string import Template
from datetime import date, datetime
from typing import Any

from acquaint.locks import ledger_lock, write_whole
from acquaint.records import (
    headings,
    join_frontmatter,
    normalize_newlines,
    normalize_title,
    section_spans,
    split_frontmatter,
    visible_lines,
)
from acquaint.resources import data_text
from acquaint.store import AcquaintError, Entity

__all__ = [
    "ANCHORED_SECTIONS",
    "DIGEST_DIR",
    "SCHEMA",
    "SCOPES",
    "append_batch",
    "digest_name",
    "digest_problems",
    "digests",
    "find_digest",
    "mark_digest",
    "sweep_digests",
    "swept",
    "new_digest",
    "parse_rows",
]

DIGEST_DIR = "digests"
SCHEMA = "acquaint/digest/v1"
#: What a watermark can cover: what the conversation said, and how its author writes.
SCOPES = ("content", "style")
#: Sections whose every item needs an ``[at: …]`` or ``[source: …]`` anchor.
ANCHORED_SECTIONS = ("Takeaways", "Themes", "Index", "Open threads")
_ANCHOR_RE = re.compile(r"\[(?:at|source):\s*[^\]]+\]")
_QUOTE_RE = re.compile(r"[\"“]([^\"”]+)[\"”]")
#: The longest quote a digest keeps, in words (POLICY.md: no whole message bodies).
MAX_QUOTE_WORDS = 25


def digest_name(ref: str) -> str:
    """The digest's file name inside the entity's folder, derived from the reference."""
    slug = re.sub(r"[^a-z0-9]+", "-", ref.lower()).strip("-")
    if not slug:
        raise AcquaintError(f"{ref!r} is not a conversation reference")
    return f"{DIGEST_DIR}/{slug}.md"


def _time(value: Any, what: str) -> str:
    text = value.isoformat() if isinstance(value, (datetime, date)) else str(value)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise AcquaintError(
            f"{what} must be an ISO 8601 time, e.g. 2026-11-03T19:37:47+01:00, not {text!r}"
        ) from None
    return text


def _when(text: str) -> datetime:
    moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.astimezone()


def _summary(entity: Entity, name: str) -> dict:
    meta, _, errors = split_frontmatter(entity[name])
    through = meta.get("through") if isinstance(meta.get("through"), dict) else {}
    return {
        "ref": meta.get("ref"),
        "file": name,
        "path": f"{entity.key}/{name}",
        "archive": meta.get("archive"),
        "through": {k: str(v) for k, v in through.items()},
        "checked": str(meta["checked"]) if meta.get("checked") else None,
        "updated": str(meta.get("updated") or ""),
        "errors": errors,
    }


def digests(entity: Entity) -> list[dict]:
    """Every digest of the entity: its reference, file and watermarks."""
    return [
        _summary(entity, name)
        for name in sorted(entity)
        if name.startswith(f"{DIGEST_DIR}/") and name.endswith(".md")
    ]


def find_digest(entity: Entity, ref: str) -> dict | None:
    """The digest of one conversation, found by the ``ref`` in its frontmatter (else by file name)."""
    found = [d for d in digests(entity) if d["ref"] == ref]
    if found:
        return found[0]
    name = digest_name(ref)
    return _summary(entity, name) if name in entity else None


def _writing(entity: Entity):
    """The right to change the entity's digests: each of them is read, changed and written back."""
    return ledger_lock(entity, DIGEST_DIR)


def new_digest(
    entity: Entity,
    ref: str,
    *,
    archive: str = "correspond",
    today: str | None = None,
) -> dict:
    """Create the digest of ``ref`` from its template, with no watermark yet. Refuses when one exists."""
    with _writing(entity):
        return _new_digest(entity, ref, archive=archive, today=today)


def _new_digest(entity: Entity, ref: str, *, archive: str, today: str | None) -> dict:
    if find_digest(entity, ref):
        raise AcquaintError(
            f"{entity.key} already has a digest of {ref}: {find_digest(entity, ref)['file']}"
        )
    name = digest_name(ref)
    text = Template(data_text("templates/digest.md")).substitute(
        ref=ref,
        archive=archive,
        name=entity.name,
        today=today or date.today().isoformat(),
    )
    write_whole(entity, name, text)
    return _summary(entity, name)


def _load(entity: Entity, ref: str) -> tuple[dict, dict, str]:
    """``(summary, frontmatter, body)`` of the digest of ``ref``; raises when it is missing or its frontmatter is broken."""
    found = find_digest(entity, ref)
    if found is None:
        raise AcquaintError(
            f"{entity.key} has no digest of {ref}; create it first (acquaint digest-new {entity.slug} {ref})"
        )
    meta, body, errors = split_frontmatter(entity[found["file"]])
    if errors:
        raise AcquaintError(f"{found['path']}: {errors[0]}; fix the frontmatter by hand")
    return found, meta, body


def _moved_watermark(
    meta: dict, through: str, scope: str, force: bool
) -> tuple[dict, Any]:
    """``(marks, previous)``: the ``through`` mapping with ``scope`` moved to ``through``. Validates only; writes nothing."""
    if scope not in SCOPES:
        raise AcquaintError(f"scope is one of {', '.join(SCOPES)}, not {scope!r}")
    through = _time(through, "through")
    marks = dict(meta.get("through") or {})
    previous = marks.get(scope)
    if previous and _when(through) < _when(previous) and not force:
        raise AcquaintError(
            f"{scope} is already processed through {previous}; moving it back to {through} needs force"
        )
    marks[scope] = through
    return marks, previous


def mark_digest(
    entity: Entity,
    ref: str,
    through: str | None = None,
    *,
    checked: str | None = None,
    scope: str = "content",
    force: bool = False,
    today: str | None = None,
) -> dict:
    """Move the watermark of ``scope`` to ``through``, and/or record when the conversation was last read (``checked``). Moving either back needs ``force``."""
    if through is None and checked is None:
        raise AcquaintError(
            "say what to record: through (the last message processed), checked (when it was last read), or both"
        )
    with _writing(entity):
        return _mark_digest(
            entity, ref, through, checked=checked, scope=scope, force=force, today=today
        )


def _mark_digest(
    entity: Entity,
    ref: str,
    through: str | None = None,
    *,
    checked: str | None = None,
    scope: str = "content",
    force: bool = False,
    today: str | None = None,
) -> dict:
    found, meta, body = _load(entity, ref)
    previous = None
    if through is not None:
        meta["through"], previous = _moved_watermark(meta, through, scope, force)
    if checked is not None:
        meta["checked"] = _moved_checked(meta, checked, force)
    meta["updated"] = today or date.today().isoformat()
    write_whole(entity, found["file"], join_frontmatter(meta, body))
    return {**_summary(entity, found["file"]), "previous": previous}


def _checked_time(value: Any, what: str = "checked") -> str:
    """An ISO 8601 time with an offset (``checked`` orders digests across machines, so a naive time would be read in each machine's own zone)."""
    text = _time(value, what)
    if datetime.fromisoformat(text.replace("Z", "+00:00")).tzinfo is None:
        raise AcquaintError(
            f"{what} needs a UTC offset, e.g. 2026-11-09T08:00:00+01:00 or ...Z, not {text!r}"
        )
    return text


def _later_than(candidate: str, before: Any) -> bool:
    """Whether ``candidate`` is later than ``before``; an unreadable ``before`` counts as earlier, so a hand-edited value can be repaired."""
    try:
        return _when(candidate) >= _when(before)
    except (ValueError, TypeError):
        return True


def _moved_checked(meta: dict, checked: str, force: bool) -> str:
    checked = _checked_time(checked)
    before = meta.get("checked")
    if before and not force and not _later_than(checked, before):
        raise AcquaintError(
            f"the conversation was already checked at {before}; moving it back to {checked} needs force"
        )
    return checked


_CHANNEL_RE = re.compile(r"[A-Za-z0-9_-]+")


def sweep_digests(
    entity: Entity,
    channel: str,
    checked: str,
    *,
    refs: Sequence[str] = (),
    archive: str = "correspond",
    force: bool = False,
    today: str | None = None,
) -> dict:
    """Stamp ``checked`` on the digests of ``channel`` that a sweep read, creating those that do not exist yet.

    With ``refs`` (conversation references ``<channel>:…``) exactly those are stamped, each
    created first when missing; without, every digest of the channel is (the sweep read the
    whole channel kind). A digest already checked later keeps that later time (unless
    ``force``), so a sweep never fails halfway: every check is made before anything is written.
    """
    if not _CHANNEL_RE.fullmatch(channel):
        raise AcquaintError(f"channel is a name like slack or whatsapp, not {channel!r}")
    checked = _checked_time(checked)
    refs = list(dict.fromkeys(r.strip() for r in refs if r.strip()))
    wrong = [
        r for r in refs if not r.startswith(f"{channel}:") or len(r) == len(channel) + 1
    ]
    if wrong:
        raise AcquaintError(
            f"refs {', '.join(wrong)} are not conversations of the channel {channel!r} (<{channel}>:<id>)"
        )
    with _writing(entity):
        existing = {
            str(d["ref"]): d
            for d in digests(entity)
            if str(d["ref"]).startswith(f"{channel}:")
        }
        targets = refs or sorted(existing)
        if not targets:
            raise AcquaintError(
                f"{entity.key} has no digest of the channel {channel!r}; name its conversations with refs to create them"
            )
        created = [
            r for r in targets if r not in existing and find_digest(entity, r) is None
        ]
        for ref in created:
            _new_digest(entity, ref, archive=archive, today=today)
        stamped, kept = [], []
        for ref in targets:
            before = (find_digest(entity, ref) or {}).get("checked")
            if before and not force and not _later_than(checked, before):
                kept.append(ref)  # read more recently by another sweep or by hand
                continue
            _mark_digest(entity, ref, checked=checked, force=True, today=today)
            stamped.append(ref)
    return {
        "channel": channel,
        "checked": checked,
        "stamped": stamped,
        "created": created,
        "kept_later": kept,
    }


def swept(entity: Entity) -> dict[str, str | None]:
    """``{channel: oldest checked time}`` over the entity's digests; ``None`` when one of the channel's digests was never (validly) checked.

    The oldest, because a sweep is only as complete as its least-recently-read conversation.
    Digests without a ``<channel>:<id>`` reference are not counted.
    """
    by_channel: dict[str, list[datetime | None]] = {}
    texts: dict[tuple[str, datetime], str] = {}
    for d in digests(entity):
        ref = str(d["ref"] or "")
        if ":" not in ref:
            continue
        channel = ref.split(":", 1)[0]
        try:
            moment = _when(d["checked"]) if d["checked"] else None
        except (ValueError, TypeError):
            moment = None
        if moment is not None:
            texts[(channel, moment)] = d["checked"]
        by_channel.setdefault(channel, []).append(moment)
    return {
        channel: None if None in moments else texts[(channel, min(moments))]  # type: ignore[type-var]
        for channel, moments in by_channel.items()
    }


#: The sections a dated batch can go under: every section of the template, in order.
BATCH_SECTIONS = ("Orientation", *ANCHORED_SECTIONS)


#: What could hide or reveal other items from the lint's reading of the body.
_HIDING_RE = re.compile(r"<!--|-->|```|~~~|[\r\n]")


def _section(name: str) -> str:
    for section in BATCH_SECTIONS:
        if name.strip().rstrip(":").lower() == section.lower():
            return section
    raise AcquaintError(f"unknown section {name!r}; use {', '.join(BATCH_SECTIONS)}")


def _lines_of(section: str, value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)) or not all(isinstance(x, str) for x in value):
        raise AcquaintError(f"{section}: expected a list of lines, got {value!r}")
    return [x.strip() for x in value if x.strip()]


def _row_anchor(anchor: str) -> str:
    """An anchor column as ``[at: …]``: a bare ISO time is wrapped, anything else is kept."""
    try:
        _time(anchor, "anchor")
    except AcquaintError:
        return anchor
    return f"[at: {anchor}]"


def parse_rows(rows: str | Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """``{section: [line, ...]}`` from a mapping, JSON text, or ``section | line | anchor`` rows (one per line; the anchor is optional).

    >>> parse_rows("takeaways | Agreed to ship | [at: 2026-11-03T10:00:00Z]")
    {'Takeaways': ['Agreed to ship [at: 2026-11-03T10:00:00Z]']}
    >>> parse_rows("Index | Kickoff | 2026-11-03T10:00:00Z")
    {'Index': ['Kickoff [at: 2026-11-03T10:00:00Z]']}
    >>> parse_rows('{"Themes": ["Pricing [source: thread-1]"]}')
    {'Themes': ['Pricing [source: thread-1]']}
    """
    if isinstance(rows, str) and rows.lstrip().startswith("{"):
        try:
            rows = json.loads(rows)
        except json.JSONDecodeError as error:
            raise AcquaintError(f"rows is not valid JSON: {error}") from error
    if isinstance(rows, Mapping):
        merged: dict[str, list[str]] = {}
        for key, value in rows.items():
            merged.setdefault(_section(key), []).extend(_lines_of(key, value))
        return merged
    if not isinstance(rows, str):
        raise AcquaintError(
            "rows must be a mapping {section: [line, ...]}, JSON text, or `section | line | anchor` rows"
        )
    found: dict[str, list[str]] = {}
    for number, row in enumerate(rows.splitlines(), 1):
        if not row.strip():
            continue
        cells = [cell.strip() for cell in row.split("|")]
        if len(cells) < 2 or not (cells[0] and cells[1]):
            raise AcquaintError(
                f"rows line {number}: expected `section | line | anchor`, got {row!r}"
            )
        # first cell the section, last the anchor, whatever is between is the line (it may hold a "|")
        line, anchor = (
            ("|".join(cells[1:-1]), cells[-1]) if len(cells) > 2 else (cells[1], "")
        )
        if anchor and not _ANCHOR_RE.search(line):
            line = f"{line} {_row_anchor(anchor)}"
        elif anchor:
            line = f"{line} | {anchor}"
        found.setdefault(_section(cells[0]), []).append(line)
    return found


def _append_under(body: str, section: str, heading: str, lines: Sequence[str]) -> str:
    """``body`` with a ``### heading`` block at the end of ``## section``, both read as the lint reads them."""
    body = normalize_newlines(body)
    span = section_spans(body).get(section)
    if span is None:
        raise AcquaintError(f"the digest has no `## {section}` section")
    first, nxt = span
    if any(
        first < n < nxt and level == 3 and title == normalize_title(heading)
        for n, level, title in headings(body)
    ):
        raise AcquaintError(f"`## {section}` already has a `### {heading}` batch")
    total = len(body.split("\n"))
    if (
        nxt > total and visible_lines(body + "\nx")[-1][2]
    ):  # an unclosed fence hides every later heading, so it runs to the end
        raise AcquaintError(
            f"`## {section}` ends inside an unclosed code fence; close it first, or the batch would be invisible to lint"
        )
    rows = body.split("\n")
    kept = rows[first : nxt - 1]
    while kept and not kept[-1].strip():
        kept.pop()
    block = [
        "",
        f"### {heading}",
        "",
        *(f"- {line}" for line in lines),
        "",
    ]  # blank line before the next section, or the final newline
    return "\n".join(rows[:first] + kept + block + rows[nxt - 1 :])


def _unanchored(body: str) -> int:
    return sum(
        rule == "unanchored"
        for _, _, rule, _ in digest_problems(join_frontmatter({"ref": "x:y"}, body))
    )


def append_batch(
    entity: Entity,
    ref: str,
    *,
    heading: str,
    rows: str | Mapping[str, Sequence[str]],
    through: str | None = None,
    scope: str = "content",
    force: bool = False,
    today: str | None = None,
) -> dict:
    """Add a dated batch (``### heading``) at the end of each named section of a digest, in one write.

    ``rows`` is ``{section: [line, ...]}``, JSON text of that, or ``section | line | anchor``
    rows. Each line becomes one bullet and must be one line. Anything that would add an item
    :func:`digest_problems` flags as unanchored under Takeaways, Themes, Index or Open threads
    is refused, and then nothing is written. With ``through`` the watermark of ``scope`` moves
    in the same write (``scope`` and ``force`` mean nothing without it).
    """
    heading = heading.strip().lstrip("#").strip()
    if not heading or len(heading.splitlines()) != 1 or _HIDING_RE.search(heading):
        raise AcquaintError(
            "a batch needs a one-line heading, e.g. the date range it covers"
        )
    batch = {k: v for k, v in parse_rows(rows).items() if v}
    if not batch:
        raise AcquaintError("rows has no lines to add")
    for section, lines in batch.items():
        for line in lines:
            if len(line.splitlines()) != 1 or _HIDING_RE.search(line):
                raise AcquaintError(
                    f"each line is one bullet, with no line break, comment or code fence in it: {line!r}"
                )
            if section in ANCHORED_SECTIONS and not _ANCHOR_RE.search(line):
                raise AcquaintError(
                    f"an item under {section} needs [at: <ISO time>] or [source: …]: {line!r}"
                )
    with _writing(entity):
        found, meta, body = _load(entity, ref)
        before = _unanchored(body)
        for (
            section
        ) in BATCH_SECTIONS:  # template order, so the result does not depend on row order
            if section in batch:
                body = _append_under(body, section, heading, batch[section])
        if _unanchored(body) > before:
            raise AcquaintError(
                "an item under Takeaways, Themes, Index or Open threads needs [at: <ISO time>] or [source: …] (a bare line, a sub-bullet, or an anchor inside a comment or code fence does not count)"
            )
        previous = None
        if through is not None:
            meta["through"], previous = _moved_watermark(meta, through, scope, force)
        meta["updated"] = today or date.today().isoformat()
        write_whole(entity, found["file"], join_frontmatter(meta, body))
    return {
        **_summary(entity, found["file"]),
        "previous": previous,
        "sections": sorted(batch),
        "lines": sum(map(len, batch.values())),
    }


def digest_problems(text: str) -> list[tuple[str, int | None, str, str]]:
    """``(severity, line, rule, message)`` for one digest file: frontmatter shape, unanchored items, long quotes."""
    from acquaint.records import blank_frontmatter, sectioned_items

    meta, _, errors = split_frontmatter(text)
    found: list[tuple[str, int | None, str, str]] = [
        ("error", None, "unparseable", e) for e in errors
    ]
    if errors:
        return found
    if not isinstance(meta.get("ref"), str) or ":" not in meta.get("ref", ""):
        found.append(
            (
                "error",
                None,
                "digest-ref",
                "ref must be a conversation reference, <channel>:<id>",
            )
        )
    through = meta.get("through") or {}
    if not isinstance(through, dict):
        found.append(
            ("error", None, "digest-through", "through must map scopes to times")
        )
        through = {}
    if meta.get("checked"):
        try:
            _checked_time(meta["checked"], "checked")
        except AcquaintError as error:
            found.append(("error", None, "digest-checked", str(error)))
    for scope, value in through.items():
        if scope not in SCOPES:
            found.append(
                (
                    "error",
                    None,
                    "digest-through",
                    f"unknown scope {scope!r}; use {', '.join(SCOPES)}",
                )
            )
        try:
            _time(value, f"through.{scope}")
        except AcquaintError as error:
            found.append(("error", None, "digest-through", str(error)))
    for section, number, item in sectioned_items(blank_frontmatter(text)):
        if section in ANCHORED_SECTIONS and not _ANCHOR_RE.search(item):
            found.append(
                (
                    "error",
                    number,
                    "unanchored",
                    f"an item under {section} needs [at: <ISO time>] or [source: …]",
                )
            )
        for quote in _QUOTE_RE.findall(item):
            if len(quote.split()) > MAX_QUOTE_WORDS:
                found.append(
                    (
                        "warning",
                        number,
                        "long-quote",
                        f"a quote of {len(quote.split())} words; keep {MAX_QUOTE_WORDS} or fewer and point at the message",
                    )
                )
    return found
