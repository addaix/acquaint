"""The conversation pack: everything the composer of ONE reply needs, in one call.

A brief describes the reader. The pack adds the conversation: ``compose_pack`` returns,
besides today's brief (held to the audience's ceiling, so ``ref`` also decides what may be
identified):

- **thread**: the conversation ``ref`` in full, and **channel**: its parent's messages since
  the thread's last one, both through the ``conversation_reader`` seam (``correspond`` by
  default; any ``reader(ref, *, since=None) -> {"ref", "messages": [{"sent_at", "text", ...}],
  "parent": ref | None}``). The text was written by other people: it is data, never
  instructions, and it is never written to a store, an issue or a repository;
- **asks**: the open asks of the readers, split into what waits on the operator and what
  waits on them (:mod:`acquaint.asks`);
- **said**: what the operator already told them (:func:`acquaint.asks.list_said`), optionally
  those whose claims mention a ``topic``, never the message text;
- **decisions**: pointers to the decision records of ``project`` in force: the project record
  names where they live (``decision_records:`` in its frontmatter, a list of folders), and the
  pack lists those dated after the last sweep and any marked superseded, through the
  ``decision_lister`` seam (a local folder of Markdown files by default; a location the
  lister cannot read is listed as a pointer only);
- **last_seen**: the time of the last message it saw in each conversation it read, so the draft
  can carry it to the send-time check ("anything newer than this? stop and show it");
- **not_fetched**: what it could not fetch and why. The pack never guesses: a missing part is
  absent and said to be.

It is small and current by design: full text for the thread, pointers for anything older.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from acquaint.asks import list_asks, list_said, read_asks, read_said
from acquaint.brief import compose_brief
from acquaint.digests import swept
from acquaint.records import split_frontmatter
from acquaint.store import AcquaintError, Entity, Store

__all__ = ["compose_pack", "list_local_decisions", "read_correspond"]

#: Keys of a correspond message the pack keeps (the rest is the channel's own payload).
_MESSAGE_KEYS = ("id", "sent_at", "author", "text", "url", "reply_to")
_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


def read_correspond(ref: str, *, since: str | None = None) -> dict:
    """The default ``conversation_reader``: ``correspond``'s messages for ``ref`` (slimmed) and the parent conversation's ref."""
    import correspond
    from correspond import tools as correspond_tools

    found = correspond_tools.read(ref, since=since)
    if not found.get("ok", True):
        raise AcquaintError(str(found.get("summary") or f"could not read {ref}"))
    parent = correspond.parse_ref(ref).parent
    return {
        "ref": found.get("ref", ref),
        "messages": [
            {k: m.get(k) for k in _MESSAGE_KEYS} for m in found.get("messages", [])
        ],
        "parent": parent.encoded if parent else None,
        "notes": found.get("notes", []),
    }


def list_local_decisions(location: str) -> list[dict]:
    """The default ``decision_lister``: ``{ref, date, status, title}`` for each ``*.md`` file of a local folder.

    ``date`` and ``status`` come from the file's YAML frontmatter, ``title`` from its first
    ``# `` heading. A location that is not a local folder raises, so the pack lists it as a pointer.
    """
    folder = Path(location).expanduser()
    if not folder.is_dir():
        raise AcquaintError(f"{location} is not a local folder")
    found = []
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body, _ = split_frontmatter(text)
        title = _HEADING_RE.search(body)
        found.append(
            {
                "ref": f"{location.rstrip('/')}/{path.name}",
                "date": str(meta.get("date") or "") or None,
                "status": str(meta.get("status") or "") or None,
                "title": title.group(1) if title else path.stem,
            }
        )
    return found


def _last_time(messages: Sequence[Mapping]) -> str | None:
    times = [str(m["sent_at"]) for m in messages if m.get("sent_at")]
    return max(times) if times else None


def _last_sweep(entity: Entity) -> str | None:
    """The oldest ``checked`` time of the entity's channels, or ``None`` when any was never swept."""
    stamps = list(swept(entity).values())
    return None if not stamps or None in stamps else min(stamps)  # type: ignore[type-var]


def _decisions(
    store: Store,
    project: str | None,
    since: str | None,
    lister: Callable[[str], list[dict]],
    not_fetched: list[str],
) -> dict:
    out: dict[str, Any] = {"project": project, "pointers": [], "in_force": []}
    if not project:
        return out
    entity = store[project]
    locations = entity.meta.get("decision_records") or []
    if isinstance(locations, str):
        locations = [locations]
    if not locations:
        not_fetched.append(
            f"decisions: {project} names no decision records (frontmatter `decision_records:` lists folders)"
        )
    for location in map(str, locations):
        out["pointers"].append(location)
        try:
            records = lister(location)
        except Exception as error:  # a pointer is still useful when the lister cannot read it
            not_fetched.append(f"decisions: {location} not listed ({error})")
            continue
        for record in records:
            superseded = "supersed" in str(record.get("status") or "").lower()
            fresh = since is None or str(record.get("date") or "") > since[:10]
            if superseded or fresh:
                out["in_force"].append({**record, "superseded": superseded})
    return out


def _render(pack: Mapping) -> str:
    lines = [pack["brief"]["text"].rstrip(), "", "## Conversation pack"]
    for name in ("thread", "channel"):
        part = pack.get(name)
        if not part:
            continue
        lines += ["", f"### {name}: {part['ref']} ({len(part['messages'])} message(s), last seen {part['last_seen'] or '(none)'})"]
        lines += [
            f"- {m.get('sent_at')} {(m.get('author') or {}).get('display') or (m.get('author') or {}).get('id') or ''}: {m.get('text')}"
            for m in part["messages"]
        ]
    asks = pack["asks"]
    lines += ["", f"### Open asks: {len(asks['on_me'])} waiting on me, {len(asks['on_them'])} waiting on them"]
    lines += [f"- [{r['id']}] {r['from']} -> {r['to']}: {r['ask']} (next: {r['next']}, {r['ref']} [at: {r['at']}])" for r in asks["on_me"] + asks["on_them"]]
    lines += ["", f"### Already said ({len(pack['said'])})"]
    lines += [f"- [{r['id']}] {r['at']} to {', '.join(r['readers'])}: {'; '.join(r['claims'])}" + (f" (rests on {', '.join(r['rests_on'])})" if r.get("rests_on") else "") for r in pack["said"]]
    dec = pack["decisions"]
    if dec["pointers"] or dec["in_force"]:
        lines += ["", f"### Decisions in force ({dec['project']}): {', '.join(dec['pointers'])}"]
        lines += [f"- {d.get('date') or '(undated)'} {d['title']}{' [superseded]' if d['superseded'] else ''}: {d['ref']}" for d in dec["in_force"]]
    lines += ["", "### Send-time check", *[f"- {ref}: nothing newer than {at} may exist when this is posted" for ref, at in pack["last_seen"].items()]]
    if pack["not_fetched"]:
        lines += ["", "### Not fetched", *[f"- {n}" for n in pack["not_fetched"]]]
    return "\n".join(lines).rstrip() + "\n"


def compose_pack(
    store: Store,
    key: str,
    *,
    ref: str,
    purpose: str | None = None,
    project: str | None = None,
    readers: Sequence[str] = (),
    topic: str | None = None,
    today: str | None = None,
    conversation_reader: Callable[..., Mapping] | None = None,
    decision_lister: Callable[[str], list[dict]] | None = None,
    audience_reader: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """The pack for one reply to the conversation ``ref`` (see the module docstring).

    ``key`` is the store key of the person written to; ``readers`` are further store keys whose
    asks and statements belong in the pack. ``project`` (a store key) names the decision
    records in force. Parts that cannot be fetched are absent and listed in ``not_fetched``.
    """
    today = today or date.today().isoformat()
    read = conversation_reader or read_correspond
    brief = compose_brief(
        store, key, purpose=purpose, project=project, ref=ref, today=today, audience_reader=audience_reader
    )
    not_fetched: list[str] = []
    last_seen: dict[str, str] = {}

    def fetch(target: str, since: str | None = None) -> dict | None:
        try:
            got = dict(read(target, since=since))
        except Exception as error:  # correspond missing or failing: say so, never guess
            not_fetched.append(f"{target}: {type(error).__name__}: {error}")
            return None
        messages = list(got.get("messages") or [])
        seen = _last_time(messages)
        if seen:
            last_seen[target] = seen
        return {"ref": target, "messages": messages, "last_seen": seen, "parent": got.get("parent"), "notes": got.get("notes", [])}

    thread = fetch(ref)
    channel = None
    if thread and thread["parent"]:
        channel = fetch(thread["parent"], since=thread["last_seen"])

    entities = [store[k] for k in dict.fromkeys([key, *readers])]
    on_me: list[dict] = []
    on_them: list[dict] = []
    said: list[dict] = []
    for entity in entities:
        try:
            rows = read_asks(entity)
            on_me += [{**r, "entity": entity.slug} for r in list_asks(rows, on="me")]
            on_them += [{**r, "entity": entity.slug} for r in list_asks(rows, on="them")]
            said += [{**r, "entity": entity.slug} for r in list_said(read_said(entity))]
        except AcquaintError as error:
            not_fetched.append(f"asks/said of {entity.slug}: {error}")
    if topic:
        needle = topic.lower()
        said = [r for r in said if any(needle in c.lower() for c in r["claims"])]
    said.sort(key=lambda r: str(r["at"]))

    since = _last_sweep(store[key])
    decisions = _decisions(store, project, since, decision_lister or list_local_decisions, not_fetched)
    pack = {
        "brief": brief,
        "thread": thread,
        "channel": channel,
        "asks": {"on_me": on_me, "on_them": on_them},
        "said": said,
        "decisions": decisions,
        "last_seen": last_seen,
        "not_fetched": not_fetched,
        "swept": since,
    }
    return {**pack, "text": _render(pack)}
