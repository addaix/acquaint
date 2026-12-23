"""Caller mode: when a request comes from a caller that may see only some records, the answer is filtered too.

A caller is somebody else's program, usually an assistant outside this machine, reached
through a gate the operator runs. The gate names it, with ``$ACQUAINT_CALLER`` or a leading
``acquaint --caller NAME``, and from then on every tool answers under that name. What it may
see is data: a list of exact record ids in ``callers.toml``, beside ``config.toml`` (outside
the shared data root, so a commit there cannot widen it), read at each call::

    [callers.outside-assistant]
    records = ["person:ada-lovelace", "project:loom"]

**Refuse, never fall back.** An unknown caller, a missing, malformed or world-writable file,
an empty list, an entry that is not an exact id, a record of the store that cannot be read:
each refuses the call. Only :data:`CALLER_TOOLS` answer, with only the arguments listed
there; a tool added later refuses until it is listed.

**How it is filtered.** The tools do not run on the store but on a :func:`caller_view` of it:
a store in memory that holds the allowed records only, already cleaned. So a record off the
list and one that does not exist are the same thing to every lookup, suggestion and error. A
record on the list whose label is ``red`` (an unknown label reads as red) or that is
``sealed_from`` anyone is left out as well: those are the markers the operator has for "do
not disclose", and the list does not override them.

In an allowed record, an item goes, whole, when it names a record that is not allowed, in
any of the ways :mod:`acquaint.redact` reads; when it refers to a record by id that is not
allowed or does not exist; when it holds an email address or an ``@handle`` that belongs to
no allowed record; or when it carries a ``[label: …]`` other than ``clear``, or a seal. What
stood under it (nested bullets, a section, the list it introduced) goes with it. Facts are
shown at ``clear`` only. Trust, contributor levels, asks, statements, digests, sources, paths
and unknown frontmatter are never shown. The answer carries one number, ``not_shown``.

**What it cannot catch**: a person who has no record, a nickname nobody recorded, a
misspelling, a name spelled out in another alphabet, one of the commonest words used as a
name without its capital (``will``), an indirect description ("the client from the north").
Those need the operator: tag the line ``[label: red]``. In somebody's own record, their first
name is theirs, even if a hidden record shares it. An allowed record's own name and id are always shown. And a
caller that can run code or read files here is not held by any of this.

Why every doubtful case hides: ``error_costs`` in ``acquaint/data/callers.yaml``.

>>> doubtful_text("prefers a call before noon"), doubtful_text("write to ada@example.org")
(None, 'an address or a handle')
"""

from __future__ import annotations

import functools
import html
import inspect
import os
import re
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import unquote

from acquaint.brief import BRIEF_SECTIONS, render_brief
from acquaint.edit import append_observation
from acquaint.facts import FACTS_FILE, OPEN_LABELS, SCHEMA as FACTS_SCHEMA, current_facts
from acquaint.lint import policy_hits
from acquaint.lookup import find_entity, normalise_handle
from acquaint.records import (
    dump_yaml,
    fact_tags,
    format_log_entry,
    headings,
    item_blocks,
    join_frontmatter,
    load_yaml_audited,
    normalize_newlines,
    parse_log,
    split_frontmatter,
    visible_lines,
)
from acquaint.redact import Names, compact, policy_words, words
from acquaint.resources import data_yaml
from acquaint.store import (
    CALLER_ENVVAR,
    ENTRY_FILE,
    KIND_DIRS,
    UNREADABLE,
    AcquaintError,
    Entity,
    Store,
    config_path,
)
from acquaint.trust import entity_label

__all__ = [
    "CALLERS_FILE",
    "CALLER_TOOLS",
    "Caller",
    "CallerError",
    "View",
    "caller_name",
    "caller_view",
    "calling_as",
    "doubtful_text",
    "for_callers",
    "guarded",
    "read_caller",
    "visible_store",
]

CALLERS_FILE = "callers.toml"
#: The tools that answer a caller, and the arguments each takes from one. Nothing else does.
CALLER_TOOLS: Mapping[str, tuple[str, ...]] = {
    "who": ("name", "field", "brief"),
    "brief": ("person", "purpose", "project"),
    "remember": ("entity", "text"),
}
#: What each says about itself to a caller: the operator's help speaks of more than a caller has.
_HELP = {
    "who": "One person, project or org, by exact id, name or alias: the record, its identity block (``brief``), or one ``field`` (``aka``, ``email``, ``name.full``). An answer says how many items are not shown.",
    "brief": "What to know before writing to someone: how to reach them, writing style, positions, facts, recent observations. ``project`` (an id) adds that project's norms; ``purpose`` is ask, reply, inform, ...",
    "remember": "Add one short observation to a record, by exact id; ``-`` reads it from stdin where there is one. Plain words only: no address, link, phone number or payment details. The operator reviews it.",
}
#: One answer for a record that does not exist and for one the caller may not see.
NOT_AVAILABLE = "no such record is available to this caller"
_NOT_RECORDED = "not recorded, or not available to this caller"
FAILED = "refused: the request could not be answered in caller mode"
_NO_CALLERS = (
    "refused: the callers file is missing or not usable; the operator has to fix it"
)
_BROKEN_STORE = (
    "refused: a record of the store cannot be read, so nothing can be checked against it; "
    "the operator can run `acquaint lint`"
)
#: ``who -f`` names that say how a record is kept, not who it is about.
_UNANSWERED_FIELDS = frozenset(
    {"path", "files", "label", "tier", "trust", "errors", "operator", "sealed_from"}
)
#: What a brief says to a caller: not the parts about the operator's own tools and audience.
_CALLER_SECTIONS = tuple(
    s
    for s in BRIEF_SECTIONS
    if s
    not in {
        "Ceiling",
        "Do not identify",
        "Withheld",
        "Already told",
        "Conversations on record",
        "Lint",
        "Before sending",
    }
)
_CALLER_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_RECORD_REF = re.compile(r"([a-z][a-z-]*):([a-z0-9][a-z0-9-]*)")
#: A caller's own observations carry this in their ``via`` field, and are never read back to one.
_VIA = "caller:"


class CallerError(AcquaintError):
    """A refusal in caller mode. Its message is fixed text: it never repeats what was asked, a path or a name."""


# --------------------------------------------------------------------- who is calling

_NAMED: ContextVar[str | None] = ContextVar("acquaint_caller", default=None)
_VIEW: ContextVar[View | None] = ContextVar("acquaint_caller_view", default=None)


def caller_name() -> str | None:
    """The caller every tool answers now, or ``None``: the operator. A variable that is set but empty is a caller nobody listed, not the operator."""
    named = _NAMED.get()
    return named if named is not None else os.environ.get(CALLER_ENVVAR)


@contextmanager
def calling_as(name: str) -> Iterator[None]:
    """Answer as ``name`` inside the ``with`` block; refused when the environment already names another caller."""
    present = caller_name()
    if present is not None and present != name:
        raise CallerError("refused: two different callers are named")
    token = _NAMED.set(name)
    try:
        yield
    finally:
        _NAMED.reset(token)


@dataclass(frozen=True)
class Caller:
    """A caller and the exact references (``person:ada-lovelace``) of the records it may see."""

    name: str
    records: frozenset[str]


def read_caller(name: str | None = None) -> Caller:
    """The caller called ``name`` (default: the one asking now), from the operator's ``callers.toml``; anything short of a usable entry raises."""
    name = caller_name() if name is None else name
    if not name or not _CALLER_NAME.fullmatch(name):
        raise CallerError("refused: this caller is not known")
    try:
        path = config_path().with_name(CALLERS_FILE)
        if os.name == "posix" and path.stat().st_mode & 0o002:
            raise CallerError(
                "refused: anyone on this machine can write the callers file; the operator has to fix it"
            )
        listed = tomllib.loads(path.read_text(encoding="utf-8"))["callers"]
    except CallerError:
        raise
    except Exception:  # noqa: BLE001 - whatever is wrong with the file, the answer is no
        raise CallerError(_NO_CALLERS) from None
    if not isinstance(listed, dict):
        raise CallerError(_NO_CALLERS)
    if name not in listed:
        raise CallerError("refused: this caller is not known")
    entry = listed[name]
    records = entry.get("records") if isinstance(entry, dict) else None
    if (
        not isinstance(records, list)
        or not records
        or set(entry) != {"records"}
        or not all(isinstance(r, str) and _RECORD_REF.fullmatch(r) for r in records)
    ):
        raise CallerError(
            "refused: this caller's entry must be one non-empty `records` list of exact ids "
            "such as person:ada-lovelace; the operator has to fix it"
        )
    return Caller(name, frozenset(records))


# ----------------------------------------------------------- what a record is known by


def _leaves(value: Any, skip: Iterable[str] = ()) -> Iterator[str]:
    """Every scalar in a parsed YAML value as text, less those under the ``skip`` keys."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key not in skip:
                yield from _leaves(item, skip)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _leaves(item, skip)
    elif value is not None and not isinstance(value, bool) and str(value).strip():
        yield str(value)


def _checked(entity: Entity) -> None:
    """Raise when anything that can name this record cannot be read in full: a name missed is a name shown."""
    profile = normalize_newlines(entity.text(ENTRY_FILE))
    parsed = split_frontmatter(profile)
    header = profile.split("\n---", 1)[0].removeprefix("---")
    texts = [profile, header if not parsed[2] else ""]
    problems = list(entity.errors)
    for name in ("identities.yaml", "rules.yaml", "links.yaml", FACTS_FILE):
        if name in entity:
            texts.append(entity[name])
    for text in texts[1:]:
        _, errors, odd_keys = load_yaml_audited(text)
        problems += errors + [kind for kind, _ in odd_keys if kind == "duplicate"]
    if FACTS_FILE in entity:
        listed = _yaml(entity, FACTS_FILE)
        if not isinstance(listed, Mapping) or not isinstance(
            listed.get("facts"), Mapping
        ):
            problems.append(FACTS_FILE)
    if problems or any(UNREADABLE in text for text in texts):
        raise CallerError(_BROKEN_STORE)


def _yaml(entity: Entity, name: str) -> Any:
    return load_yaml_audited(entity.text(name))[0]


@dataclass
class _KnownBy:
    """What names a record: ``names`` (their words count alone too), ``whole`` forms, and email ``domains``."""

    names: list[str] = field(default_factory=list)
    whole: list[str] = field(default_factory=list)
    domains: set[str] = field(default_factory=set)

    def add_handle(self, value: str) -> None:
        """An address, a handle, a phone number or a page, with the parts of it that identify. A date or a small number names nobody."""
        if _ISO_TIME.fullmatch(value.strip()) or re.fullmatch(r"[\d.,\s]{1,6}", value):
            return
        self.whole.append(value)
        local, at, domain = value.strip().partition("@")
        if at and local and "/" not in value:
            if local.lower() not in policy_words("shared_mailboxes") and len(local) > 2:
                self.whole.append(local.split("+", 1)[0])
            self.domains.add(domain.lower())
        digits = re.sub(r"\D", "", value)
        if len(digits) >= 7 and not re.search(r"[^\W\d_]{2}", value):
            self.whole.append(digits[-8:])  # with or without the country code
        if "/" in value:
            bare = re.sub(r"^[a-z]+://(www\.)?", "", value.strip(), flags=re.IGNORECASE)
            parts = [p.lstrip("@~") for p in bare.split("/")]
            if "://" in value and parts[0].lower() not in policy_words(
                "shared_page_words"
            ):
                self.domains.add(parts[0].lower())
            parts = parts["://" in value :]
            shared = policy_words("shared_page_words")
            self.whole += [bare, *(p for p in parts if len(p) > 2 and p.lower() not in shared)]  # fmt: skip


def _listed_facts(entity: Entity) -> Mapping[str, Any]:
    """Every fact as written, usable or not (:func:`_checked` made sure the file is a list of facts)."""
    return _yaml(entity, FACTS_FILE)["facts"] if FACTS_FILE in entity else {}


def _fact_values(fact: Any) -> Iterator[str]:
    return _leaves(fact.get("value") if isinstance(fact, Mapping) else fact)


def _known_by(entity: Entity) -> _KnownBy:
    """Everything recorded that names an entity, from every file that can hold such a thing."""
    longest = data_yaml("callers.yaml")["limits"]["form_words"]
    generic = policy_words("generic_keys")
    found = _KnownBy()
    meta = entity.meta
    # `john-smith--example-org`: the qualifier is another record's name, not a part of this one
    found.names = [entity.slug.split("--")[0], entity.name, *entity.aka]
    titles = [title for _, level, title in headings(entity.body) if level == 1]
    found.whole = [entity.slug, *found.names, *titles, *_leaves(meta.get("vocabulary"))]
    for value in _leaves(meta, generic | {"id", "name", "aka", "vocabulary"}):
        if len(words(value)) <= longest:
            found.add_handle(value)
    for value in _leaves(_yaml(entity, "identities.yaml"), generic):
        found.add_handle(value)
    for name, fact in _listed_facts(entity).items():
        topic = str(name).split(".")[0]
        if topic in policy_words("generic_facts"):
            continue
        for value in _fact_values(fact):
            if topic in ("name", "nickNames", "nicknames"):
                found.names.append(value)
            if len(words(value)) <= longest:
                found.add_handle(value)
    for rule in entity.rules:  # a conversation's name often is the project's
        for value in _leaves(rule.get("do")):
            if re.search(r"[:@#]", value) and len(words(value)) <= longest:
                page = "://" in value
                found.add_handle(value if page else value.partition(":")[2] or value)
    return found


# ------------------------------------------------------------------------ the filter

_EMAIL = re.compile(r"[^\s<>()\[\]{},;:\"'|/]+@[^\s<>()\[\]{},;:\"'|/@]+")
_HANDLE = re.compile(r"(?<![\w@./])@([\w][\w.-]*)")
#: ``[source: self: "…"]``: who said it, not the record of that name.
_SOURCE_KIND = re.compile(r"(\[\s*source:\s*|^\s*)(self|operator)\b", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s")
_LOG_FILE = re.compile(r"log/\d{4}-\d{2}\.md")
_TAG = re.compile(r"\[[^\]]*\]")
_UNDERLINE = re.compile(r"^ {0,3}(=+|-+)\s*$")


class _Filter:
    """Whether a text of one allowed record may be shown."""

    def __init__(
        self,
        hidden: Iterable[Names],
        *,
        own: Iterable[str],
        others: Iterable[str],
        addresses: Iterable[str],
        records: frozenset[str],
        kinds: Iterable[str],
    ):
        self.hidden = tuple(hidden)
        self.allowed = Names([*own, *others], exact=True)
        self.addresses = set(addresses)
        self.records = records
        singular, folders = set(kinds) | set(KIND_DIRS), set(KIND_DIRS.values())
        folders |= {f"{k}s" for k in singular} | {f"{k[:-1]}ies" for k in singular if k.endswith("y")}  # fmt: skip
        every = "|".join(
            sorted(map(re.escape, singular | folders), key=len, reverse=True)
        )
        plural = "|".join(sorted(map(re.escape, folders), key=len, reverse=True))
        self._ref = re.compile(
            rf"(?<![\w/-])(?:(?:{every}):|(?:{plural})/)[a-z0-9][\w-]*", re.IGNORECASE
        )

    def shows(self, text: Any) -> bool:
        """``False`` when the text names, refers to, or gives an address of anything not allowed, or carries a label or a seal."""
        text = str(text)
        tags = fact_tags(text)
        if (
            tags["problems"]
            or tags["sealed_from"]
            or tags["label"] not in (None, *OPEN_LABELS)
        ):
            return False
        text = _SOURCE_KIND.sub(r"\1", text)
        decoded = html.unescape(unquote(text))
        for reading in (text, decoded):
            for found in self._ref.finditer(reading):
                if found.group(0).lower() not in self.records:
                    return False
            for found in _EMAIL.finditer(reading):
                if normalise_handle("email", found.group(0).strip(".")) not in self.addresses:  # fmt: skip
                    return False
            for found in _HANDLE.finditer(reading):
                if found.group(1).rstrip(".-").lower() not in self.addresses:
                    return False
        # an allowed record's reference is exact: its words are nobody else's name
        text = self._ref.sub(" ", text)
        return not any(
            names.found_in(text, allowed=self.allowed) for names in self.hidden
        )

    def shows_all(self, value: Any) -> bool:
        """:meth:`shows`, for every key and value of a parsed YAML value."""
        if isinstance(value, Mapping):
            return all(
                self.shows(k) and self._refers_to_allowed(k, v) and self.shows_all(v)
                for k, v in value.items()
            )
        if isinstance(value, (list, tuple)):
            return all(map(self.shows_all, value))
        return value is None or self.shows(value)

    def _refers_to_allowed(self, key: Any, value: Any) -> bool:
        """A bare id under ``project:`` or ``affiliation:`` is a reference too, to a record that must be allowed."""
        if key not in ("project", "affiliation", "org", "group", "person"):
            return True
        ids = {ref.partition(":")[2] for ref in self.records if ":" in ref}
        return all(str(v).lower() in ids | self.records for v in _leaves(value))

    def markdown(self, text: str) -> tuple[str, int]:
        """The text without the items that may not be shown, nor what stood under them, and how many went. Comments go uncounted."""
        lines = [line for _, line, _ in visible_lines(text)]
        keep = [True] * len(lines)
        dropped = 0
        under_heading: int | None = None  # the level of the heading that went
        under_indent: int | None = None  # the indent of the item that went
        under_header: int | None = None  # the table whose header row went
        introduced = False  # what went ended with a colon: the list after it is about it
        for block in _blocks(text):
            if block.level is not None:
                under_indent, introduced = None, False
                if under_heading is not None and block.level <= under_heading:
                    under_heading = None
            elif under_indent is not None and block.indent <= under_indent:
                under_indent = None
            inside = (
                under_heading is not None
                or under_indent is not None
                or introduced
                or (block.table is not None and block.table == under_header)
            )
            if not inside and self.shows(block.text):
                continue
            keep[block.first : block.last] = [False] * (block.last - block.first)
            dropped += 1
            if inside:
                continue
            if block.level is not None:
                under_heading = block.level
            elif block.first == block.table:
                under_header = block.table
            else:
                under_indent = block.indent
            introduced = _TAG.sub("", block.text).rstrip(" *_").endswith(":")
        shown = "\n".join(line for line, kept in zip(lines, keep) if kept)
        return re.sub(r"\n{3,}", "\n\n", shown).strip("\n") + "\n", dropped


@dataclass(frozen=True)
class _Block:
    """Lines shown or not as one thing: a heading, a bullet or paragraph with its wrapped lines, a table row, a whole code fence."""

    first: int
    last: int  # not included
    text: str
    indent: int = 0
    level: int | None = None  # of a heading
    table: int | None = None  # the first line of the table a row is in


def _blocks(text: str) -> list[_Block]:
    """The blocks of a Markdown text, in order: every line that is not blank is in one."""
    lines = visible_lines(text)
    raw = [line for _, line, _ in lines]
    found: list[_Block] = []
    taken: set[int] = set()

    def add(first: int, last: int, content: str, **more) -> None:
        start = raw[first].expandtabs(4)
        indent = len(start) - len(start.lstrip())
        found.append(_Block(first, last, content, indent, **more))
        taken.update(range(first, last))

    for number, level, _ in headings(text):
        add(number - 1, number, raw[number - 1], level=level)
    for _, first, last, item in item_blocks(text):
        if raw[first - 1].lstrip().startswith("|"):
            for i in range(first - 1, last):
                add(i, i + 1, raw[i], table=first - 1)
            continue
        underlined = last < len(raw) and _UNDERLINE.match(raw[last])
        if underlined and not _BULLET.match(raw[first - 1]):
            add(first - 1, last, item, level=1 if "=" in raw[last] else 2)
        else:
            add(first - 1, last, item)
    fence: list[int] = []
    for index, (_, _, in_code) in enumerate([*lines, (0, "", False)]):
        if in_code:
            fence.append(index)
        elif fence:
            add(fence[0], index, "\n".join(raw[fence[0] : index]))
            fence = []
    for index, line in enumerate(raw):
        if line.strip() and index not in taken:
            add(index, index + 1, line)
    return sorted(found, key=lambda block: block.first)


# -------------------------------------------------------------------------- the view


@dataclass
class View:
    """A store of what one caller may see, and how many items of each record were left out."""

    store: Store
    not_shown: Counter


def _marked(entity: Entity) -> bool:
    """Whether the operator marked the record as not to be disclosed: a ``red`` label, or a seal against anyone."""
    return entity_label(entity.meta, entity.kind) == "red" or any(
        True for _ in _leaves(entity.meta.get("sealed_from"))
    )


def caller_view(
    store: Store, records: Iterable[str], *, today: str | None = None
) -> View:
    """The store as seen by someone who may see only ``records`` (exact references): a new store in memory, never written back."""
    today = today or date.today().isoformat()
    if store.misnamed():
        raise CallerError(_BROKEN_STORE)
    everyone = {key: store[key] for key in store}
    for entity in everyone.values():
        _checked(entity)
    records = frozenset(records)
    allowed = {k: e for k, e in everyone.items() if e.ref in records and not _marked(e)}
    hidden = {k: e for k, e in everyone.items() if k not in allowed}

    names, whole, domains = [], [], set()
    for entity in hidden.values():
        known = _known_by(entity)
        names += known.names
        whole += known.whole
        domains |= known.domains
    # a link to a record nobody made still names something
    for entity in everyone.values():
        for link in entity.links:
            target = str(link.get("to") or "")
            if not _finds(store, target):
                whole.append(re.split(r"[:/]", target)[-1])
    theirs = [e.name for e in allowed.values()]
    # an allowed record named in a hidden one (its owner, say) is still allowed
    public = Names([*theirs, *(e.slug for e in allowed.values())], exact=True)
    called = Names(names, exact=True)
    whole = [w for w in whole if w not in public or w in called]
    refs = frozenset(
        form
        for e in allowed.values()
        for form in (e.ref, e.key, f"{e.kind_dir}:{e.slug}")
    )

    hidden_names = Names(whole, names)

    def builder(*hidden: Names) -> _Builder:
        return _Builder(
            hidden=hidden,
            others=[n for n in theirs if len(words(n)) > 1 and n not in called],
            records=refs,
            kinds={e.kind for e in everyone.values()},
            today=today,
        )

    def addresses(built: _Builder) -> set[str]:
        return set().union(*(built.own_addresses(k, e) for k, e in allowed.items()))

    # a mail domain names its owner, unless an allowed record has an address there as well
    shared = {a.partition("@")[2] for a in addresses(builder(hidden_names))}
    built = builder(hidden_names, Names(domains - shared - policy_words("mail_hosts")))
    shown_addresses = addresses(built)
    files: dict[str, str] = {}
    for key, entity in allowed.items():
        files |= built.files_of(key, entity, shown_addresses)
    return View(Store(files=files, self_id=store.self_id), built.not_shown)


def _finds(store: Store, ref: str) -> str | None:
    try:
        return store.find(ref)
    except (KeyError, AcquaintError):
        return None


class _Builder:
    """Writes the cleaned files of allowed records, counting what it leaves out."""

    def __init__(
        self,
        *,
        hidden: tuple[Names, ...],
        others: list[str],
        records: frozenset[str],
        kinds: Iterable[str],
        today: str,
    ):
        self.not_shown: Counter = Counter()
        self._others = others
        self._records, self._kinds, self._today = records, kinds, today
        self._hidden = hidden
        self._own: dict[str, tuple[list[str], list[dict]]] = {}

    def _filter(
        self, own: Iterable[str], addresses: Iterable[str], extra: Iterable[str] = ()
    ) -> _Filter:
        return _Filter(
            (*self._hidden, Names(extra)),
            own=own,
            others=self._others,
            addresses=addresses,
            records=self._records,
            kinds=self._kinds,
        )

    def own_addresses(self, key: str, entity: Entity) -> set[str]:
        """Settle which names, aliases and identities of the record are shown, and return its addresses as compared."""
        name = [entity.name, entity.slug, *entity.name.split()]
        withheld = self._facts(entity)[1]
        judge = self._filter(name, (), withheld)
        aka = [a for a in entity.aka if judge.shows(a)]
        self.not_shown[key] += len(entity.aka) - len(aka)
        shown, addresses = [], set()
        for identity in entity.identities:
            row = {k: identity.get(k) for k in ("platform", "value", "status")}
            value = str(row["value"] or "")
            address = normalise_handle(
                "email" if "@" in value.strip("@") else None, value
            )
            judge = self._filter([*name, *aka], {address}, withheld)
            if value and all(judge.shows(v) for v in row.values() if v is not None):
                shown.append({k: v for k, v in row.items() if v is not None})
                addresses.add(address)
            else:
                self.not_shown[key] += 1
        self._own[key] = ([*name, *aka, *(str(i["value"]) for i in shown)], shown)
        return addresses

    def files_of(self, key: str, entity: Entity, addresses: set[str]) -> dict[str, str]:
        """The record's files as this caller may read them. A file that is not named here is not shown."""
        own, identities = self._own[key]
        facts, withheld, kept_back = self._facts(entity)
        # an amber number written out in a sentence is still amber
        judge = self._filter(own, addresses, withheld)
        shown = [f for f in facts.items() if judge.shows(f[0]) and self._fact_shows(judge, f[1])]  # fmt: skip
        self.not_shown[key] += kept_back + len(facts) - len(shown)

        files = {ENTRY_FILE: self._profile(key, entity, judge, own)}
        lists = {
            "identities.yaml": ("identities", identities),
            "links.yaml": ("links", self._links(key, entity, judge)),
            "rules.yaml": ("rules", self._rules(key, entity, judge)),
        }
        for name, (top, rows) in lists.items():
            if rows:
                files[name] = dump_yaml({top: rows})
        if shown:
            files[FACTS_FILE] = dump_yaml({"schema": FACTS_SCHEMA, "facts": dict(shown)})
        if "style.md" in entity:
            meta, body, _ = split_frontmatter(entity["style.md"])
            meta = {k: v for k, v in meta.items() if k in ("ai_tolerance", "disclosure") and judge.shows_all(v)}  # fmt: skip
            files["style.md"] = join_frontmatter(meta, self._markdown(key, judge, body))
        if "views.md" in entity:
            body = split_frontmatter(entity["views.md"])[1]
            files["views.md"] = self._markdown(key, judge, body)
        for name in entity:
            if _LOG_FILE.fullmatch(name):
                if log := self._log(key, entity[name], judge):
                    files[name] = log
        return {f"{key}/{name}": text for name, text in files.items()}

    def _markdown(self, key: str, judge: _Filter, text: str) -> str:
        shown, dropped = judge.markdown(text)
        self.not_shown[key] += dropped
        return shown

    def _profile(self, key: str, entity: Entity, judge: _Filter, own: list[str]) -> str:
        meta: dict[str, Any] = {"kind": entity.kind, "id": entity.slug, "name": entity.name}  # fmt: skip
        if aka := [a for a in entity.aka if a in own]:
            meta["aka"] = aka
        shown = policy_words("shown_frontmatter") - {*meta, "aka"}
        for name in sorted(shown & entity.meta.keys()):
            if judge.shows_all(entity.meta[name]):
                meta[name] = entity.meta[name]
            else:
                self.not_shown[key] += 1
        if entity.meta.get("operator") is True:
            meta["operator"] = True
        return join_frontmatter(meta, self._markdown(key, judge, entity.body))

    def _links(self, key: str, entity: Entity, judge: _Filter) -> list[dict]:
        rows = []
        for link in entity.links:
            target = _finds(entity.store, str(link.get("to") or ""))
            row = {k: link[k] for k in ("relation", "role", "since", "until") if link.get(k)}  # fmt: skip
            if target and entity.store[target].ref in self._records and judge.shows_all(row):  # fmt: skip
                rows.append({"to": entity.store[target].ref, **row})
            else:
                self.not_shown[key] += 1
        return rows

    def _rules(self, key: str, entity: Entity, judge: _Filter) -> list[dict]:
        rows = [r for r in entity.rules if judge.shows_all(r)]
        self.not_shown[key] += len(entity.rules) - len(rows)
        return rows

    def _facts(self, entity: Entity) -> tuple[dict[str, dict], list[str], int]:
        """The ``clear`` facts in force, the values of all the others as they may be written, and how many those are."""
        current = current_facts(entity, self._today)
        clear = {
            name: {
                "value": fact["value"],
                "label": "clear",
                "source": "kept from callers",
                "recorded": fact["recorded"],
            }
            for name, fact in current.items()
            if fact.get("label") in OPEN_LABELS and fact.get("pointer") is None
        }
        others = [f for n, f in _listed_facts(entity).items() if n not in clear]
        values = _KnownBy()
        for fact in others:
            for value in _fact_values(fact):
                if len(compact(value)) > 3:
                    values.add_handle(value)
        return clear, values.whole, len(others)

    @staticmethod
    def _fact_shows(judge: _Filter, fact: dict) -> bool:
        """A clear fact may hold an address nobody else listed: the operator labelled that very value."""
        given = {normalise_handle("email", v) for v in _leaves(fact["value"]) if "@" in v}
        held, judge.addresses = judge.addresses, judge.addresses | given
        try:
            return judge.shows_all(fact["value"])
        finally:
            judge.addresses = held

    def _log(self, key: str, text: str, judge: _Filter) -> str:
        """The observations that may be shown. What a caller wrote is never read back to one, nor counted: whether it went missing would tell which names are on record."""
        kept = []
        for entry in parse_log(text):
            if str(entry.get("via", "")).startswith(_VIA):
                continue
            if all(judge.shows(value) for value in entry.values()):
                said = {k: entry.get(k) for k in ("text", "source")}
                kept.append(
                    format_log_entry(
                        entry["id"],
                        entry["date"],
                        entry["kind"],
                        said["text"],
                        source=said["source"],
                    )
                )
            else:
                self.not_shown[key] += 1
        return "\n".join(kept)


# ---------------------------------------------------------------- what a caller writes

_ISO_TIME = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[t ]\d{1,2}:\d{2}(?::\d{2})?)?\b|\b\d{1,2}:\d{2}\b")  # fmt: skip
_DOUBTFUL = (
    ("an address or a handle", r"@|\[at\]|\(at\)|\bat\b.{1,60}\bdot\b"),
    (
        "a link",
        r"://|\b\d{1,3}(?:\.\d{1,3}){3}\b|\bwww\.|\b(?:mailto|tel|sms|https?|ftp|file|data|javascript):",
    ),
    ("a link, a file name or a handle", r"\b[\w-]+\.[a-z]{2,}\b|\b[a-z][\w-]*:[^\s]"),
    ("a phone number", r"\+?\d(?:[\s().\-/]*\d){6,}"),
    (
        "payment details",
        r"\b[a-z]{2}\d{2}(?:\s?[a-z0-9]{4}){2,}|\b(?:iban|swift|bic|sort code|cvv|cvc|paypal|venmo|"
        r"bitcoin|btc|ethereum|(?:account|routing|card) (?:number|no)|(?:credit|debit|bank) card|"
        r"bank (?:account|details)|wallet)\b",
    ),
    ("a key or a long code", r"\b(?=[a-z]*\d)(?=\d*[a-z])[a-z0-9_]{20,}\b"),
    (
        "a postal address",
        r"\b\d{1,5}[a-z]?,?\s+(?:\w+\s+){0,3}(?:street|st|road|rd|avenue|ave|lane|drive|boulevard|blvd|square|court)\b"
        r"|\b(?:rue|via|calle|avenue|boulevard)\s+(?:\w+\s+){0,4}\d{1,5}\b|\b\w+(?:strasse|straße|platz)\s+\d{1,4}\b",
    ),
    ("markup or a tag", r"[\[\]<>{}`]"),
)


def doubtful_text(text: str) -> str | None:
    """What in ``text`` an outside caller may not have recorded, or ``None``: patterns tuned to refuse when in doubt."""
    if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp") for c in text):
        return "a control or invisible character"
    for reading in (text, html.unescape(unquote(text))):
        plain = _ISO_TIME.sub(" ", unicodedata.normalize("NFKC", reading).casefold())
        for what, pattern in _DOUBTFUL:
            if re.search(pattern, plain):
                return what
    if hits := policy_hits(text):
        return f"something the policy keeps out ({hits[0][0]})"
    return None


# ------------------------------------------------------------------------ the answers


def _available(view: View, name: str, *, names: bool = True) -> Entity:
    try:
        return view.store[find_entity(view.store, name, names=names)]
    except (AcquaintError, KeyError):
        raise CallerError(NOT_AVAILABLE) from None


def _who(tool: Callable, view: View, caller: Caller, given: dict) -> dict:
    wanted = str(given.get("field") or "").strip().lower()
    if given.get("field") is not None and (not wanted or wanted in _UNANSWERED_FIELDS):
        return {"ok": False, "summary": _NOT_RECORDED}
    found = tool(**given)
    if not found["ok"]:
        if "candidates" not in found:
            return {"ok": False, "id": found["id"], "summary": _NOT_RECORDED}
        listed = found["candidates"]
        known = [entity.ref for entity in view.store.values()]
        return {
            "ok": False,
            "candidates": [{"id": c["id"], "name": c["name"]} for c in listed],
            "known": known,
            "summary": f"{NOT_AVAILABLE}; available: {', '.join(known) or 'none'}",
        }
    for hidden in ("path", "files", "warnings"):
        found.pop(hidden, None)
    not_shown = view.not_shown[found["key"]]
    if "text" in found:
        found["text"] = found["text"].rstrip("\n") + _note(not_shown)
    return {**found, "not_shown": not_shown}


def _brief(tool: Callable, view: View, caller: Caller, given: dict) -> dict:
    entity = _available(view, given["person"])
    left_out = view.not_shown[entity.key]
    purposes = data_yaml("purposes.yaml")["purposes"]
    purpose = given.get("purpose")
    if purpose is not None and str(purpose).lower() not in purposes:
        raise CallerError(f"unknown purpose; known: {', '.join(purposes)}")
    if (project := given.get("project")) is not None:
        found = _available(view, project)
        if found.kind != "project":
            raise CallerError(NOT_AVAILABLE)
        left_out += view.not_shown[found.key]
        project = found.slug
    brief = tool(entity.ref, purpose=purpose, project=project)
    wanted = brief["sections"] or BRIEF_SECTIONS
    brief["sections"] = [s for s in wanted if s in _CALLER_SECTIONS]
    brief["lint"] = {"errors": 0, "warnings": 0}
    brief["text"] = render_brief(entity, brief).rstrip("\n") + _note(left_out)
    for hidden in ("lint", "digests", "warnings"):
        brief.pop(hidden, None)
    return {**brief, "not_shown": left_out}


def _note(count: int) -> str:
    if not count:
        return "\n"
    return f"\n\n({count} item{'s' if count > 1 else ''} on record not shown to this caller; what looks missing above may be among them.)\n"


def _remember(tool: Callable, view: View, caller: Caller, given: dict) -> dict:
    entity = _available(view, given["entity"], names=False)  # a write needs the exact id
    text = str(given["text"]).rstrip("\r\n")
    longest = data_yaml("callers.yaml")["limits"]["observation_chars"]
    if not compact(text):
        raise CallerError("refused: there is nothing to record")
    if len(text) > longest:
        raise CallerError(f"refused: an observation has at most {longest} characters")
    if problem := doubtful_text(text):
        raise CallerError(f"refused: the text has {problem}; nothing was recorded")
    append_observation(
        Store(),
        entity.ref,
        text,
        kind="observation",
        source=f"caller {caller.name}, not verified",
        via=f"{_VIA}{caller.name}",
    )
    return {
        "ok": True,
        "id": entity.slug,
        "kind": "observation",
        "summary": f"recorded an observation for {entity.slug}, for the operator to review",
    }


_ANSWERS = {"who": _who, "brief": _brief, "remember": _remember}


def visible_store(data_dir: str | None) -> Store | None:
    """The store a tool must read now: the caller's view, or ``None`` when nobody but the operator is asking."""
    if caller_name() is None:
        return None
    view = _VIEW.get()
    if view is None or data_dir is not None:
        raise CallerError(FAILED)
    return view.store


def _answer(tool: Callable, args: tuple, kwargs: dict) -> dict:
    """What ``tool`` says to the caller asking now. Every failure becomes fixed text, with nothing chained to it."""
    failure = FAILED
    try:
        caller = read_caller()
        takes = CALLER_TOOLS.get(tool.__name__)
        if takes is None:
            raise CallerError(f"refused: a caller may use only {', '.join(CALLER_TOOLS)}")
        signature = inspect.signature(tool)
        given = dict(signature.bind(*args, **kwargs).arguments)
        for name in set(given) - set(takes):
            if given.pop(name) != signature.parameters[name].default:
                raise CallerError(
                    f"refused: a caller may give {tool.__name__} only {', '.join(takes)}"
                )
        view = caller_view(Store(), caller.records)
        token = _VIEW.set(view)
        try:
            return _ANSWERS[tool.__name__](tool, view, caller, given)
        finally:
            _VIEW.reset(token)
    except CallerError as refusal:
        failure = str(refusal)
    except Exception:  # noqa: BLE001 - its message could hold a path, a name or a line of a record
        pass
    raise CallerError(failure)


def guarded(tool: Callable) -> Callable:
    """The tool, answering a caller only as :data:`CALLER_TOOLS` allows, and the operator exactly as before."""

    @functools.wraps(tool)
    def answer(*args, **kwargs):
        if caller_name() is None:
            return tool(*args, **kwargs)
        return _answer(tool, args, kwargs)

    return answer


def for_callers(tools: Iterable[Callable]) -> list[Callable]:
    """The tools a caller may use, each with only the arguments a caller may give: what a surface offers in caller mode."""

    def narrowed(tool: Callable) -> Callable:
        @functools.wraps(tool)
        def narrow(*args, **kwargs):
            return tool(*args, **kwargs)

        signature = inspect.signature(tool)
        takes = CALLER_TOOLS[tool.__name__]
        narrow.__doc__ = _HELP[tool.__name__]
        narrow.__signature__ = signature.replace(
            parameters=[p for n, p in signature.parameters.items() if n in takes]
        )
        return narrow

    return [narrowed(tool) for tool in tools if tool.__name__ in CALLER_TOOLS]
