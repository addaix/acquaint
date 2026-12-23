"""Caller mode: when a request comes from a caller that may see only some records, the answer is filtered too.

A caller is somebody else's program, usually an assistant outside this machine, reached
through a gate the operator runs. The gate names it, with ``$ACQUAINT_CALLER`` or a leading
``acquaint --caller NAME``, and from then on every tool answers under that name. What it may
see is data: a list of exact record ids in ``callers.toml``, beside ``config.toml`` (outside
the shared data root, so a commit there cannot widen it), read at each call::

    [callers.outside-assistant]
    records = ["person:ada-lovelace", "project:loom"]

**Refuse, never fall back.** An unknown caller, a missing or malformed file, one that
somebody else owns or can write (or whose folder they can), an empty list, an entry that is
not an exact id, a record of the store that cannot be read, that has no entry file, or whose
name YAML does not read as text, or with a file nobody reads: each refuses the call, and each
is an error of ``acquaint lint`` (:func:`acquaint.lint.naming_problems`, one list for both).
So does a store that keeps changing while it is read. Only :data:`CALLER_TOOLS` answer, with only the arguments listed
there; a tool added later refuses until it is listed.

**How it is filtered.** The store is copied into memory once, and that copy is what is
checked and used. The tools run on a :func:`caller_view` of it: a store that holds the allowed
records only, already cleaned. So a record off the
list and one that does not exist are the same thing to every lookup, suggestion and error. A
record on the list whose label is ``red`` (an unknown label reads as red) or that is
``sealed_from`` anyone is left out as well: those are the markers the operator has for "do
not disclose", and the list does not override them.

In an allowed record, an item goes, whole, when it names a record that is not allowed, in
any of the ways :mod:`acquaint.redact` reads (one word of a name is enough, wherever the name
is kept: ``name_keys`` in ``callers.yaml``, and any field nobody listed); when it refers to a record by id that is not
allowed or does not exist; when it holds an email address or an ``@handle`` that belongs to
no allowed record; or when it carries a label other than ``clear``, or a seal, as a tag or as
a field of a page, a link, an identity, a rule or a log entry. What
stood under it (nested bullets, a section, the list it introduced) goes with it. Facts are
shown at ``clear`` only. Trust, contributor levels, asks, statements, digests, sources, paths
and unknown frontmatter are never shown. The answer carries one number, ``not_shown``.

**What a caller writes** is text of a program nobody checked. Patterns refuse the plain cases
(:func:`doubtful_text`) and cannot close this. What does is where it goes: never read back to a
caller, never among the operator's observations, but quoted in a section of its own of their
brief, and only so many per caller and per record until the operator reviews them.

**What it cannot catch**: a person who has no record, a nickname nobody recorded, a
misspelling, a name spelled out in another alphabet, half of a name in a script without spaces
(Chinese, Japanese), one of the commonest words used as a
name without its capital (``will``), a plain word of an org's or a project's name without its
capital (``principles``), an indirect description ("the client from the north").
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
from acquaint.facts import (
    FACTS_FILE,
    FACTS_HELD_FILE,
    OPEN_LABELS,
    SCHEMA as FACTS_SCHEMA,
    current_facts,
)
from acquaint.lint import SOURCED_FILES, files_with_names, naming_problems, policy_hits
from acquaint.lookup import find_entity, normalise_handle
from acquaint.records import (
    CALLER_VIA,
    log_place,
    dump_yaml,
    fact_tags,
    format_log_entry,
    from_caller,
    headings,
    item_blocks,
    join_frontmatter,
    read_in_full,
    reviewed_through,
    parse_log,
    visible_lines,
)
from acquaint.redact import Names, compact, policy_words, singulars, words
from acquaint.resources import data_yaml
from acquaint.store import (
    CALLER_ENVVAR,
    ENTRY_FILE,
    KIND_DIRS,
    UNREADABLE,
    AcquaintError,
    Entity,
    Store,
    StoreChanged,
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
    "hiding_words",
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
        "Notes from outside callers",
        "Lint",
        "Before sending",
    }
)
_CALLER_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_RECORD_REF = re.compile(r"([a-z][a-z-]*):([a-z0-9][a-z0-9-]*)")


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
        with open(path, "rb") as file:
            if os.name == "posix":
                # the file opened, the folder it is in, and the one it was found in
                for found in (os.fstat(file.fileno()), path.resolve().parent.stat(), path.parent.stat()):  # fmt: skip
                    if found.st_mode & 0o022 or found.st_uid != os.geteuid():
                        raise CallerError(
                            "refused: the callers file or its folder belongs to, or can be written by, somebody else; the operator has to fix it"
                        )
            listed = tomllib.loads(file.read().decode("utf-8"))["callers"]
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


def _leaves(value: Any) -> Iterator[str]:
    """Every scalar in a parsed YAML value, as text."""
    for _, leaf in _fields(value):
        yield leaf


def _fields(
    value: Any, key: str = "", skip: Iterable[str] = ()
) -> Iterator[tuple[str, str]]:
    """``(key, text)`` for every scalar in a parsed YAML value, under the nearest key above it; nothing under the ``skip`` keys. A yes or no is not text.

    The ``value`` of a row whose ``platform`` is a kind of name (``display_name``) is under that.
    """
    if isinstance(value, Mapping):
        platform = _key(value.get("platform") or "")
        for name, item in value.items():
            if name not in skip:
                called = name == "value" and platform in _plain_names()
                yield from _fields(item, platform if called else str(name), skip)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _fields(item, key, skip)
    elif value is not None and not isinstance(value, bool) and str(value).strip():
        yield key, str(value)


def _key(name: Any) -> str:
    """The key of a field, however it is spelled."""
    return re.sub(r"[\s-]+", "_", str(name).strip().lower())


def _plain_names() -> frozenset[str]:
    """The fields whose value is a name, not a handle."""
    return policy_words("name_keys") - policy_words("handle_keys")


def _keys_that_name(value: Any, fields_at: int = 1) -> Iterator[str]:
    """The keys of a parsed YAML value that are data, not fields: ``{wintermute: at work}`` under ``known_as``. Fields stand at the first ``fields_at`` levels; there, only a key with a capital is taken for a name, and below them every key ``callers.yaml`` does not list."""
    if isinstance(value, Mapping):
        listed = policy_words("name_keys") | policy_words("record_keys")
        listed |= policy_words("generic_keys")
        for name, item in value.items():
            known = _key(name) in listed
            if not known and (fields_at < 1 or str(name)[:1].isupper()):
                yield str(name)
            if _key(name) not in policy_words("generic_keys"):
                yield from _keys_that_name(item, fields_at - 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _keys_that_name(item, fields_at)


def _is_form(value: str) -> bool:
    """Whether a value can be a name or an address: one without a space (a long link), or of few words. The rest are sentences."""
    longest = data_yaml("callers.yaml")["limits"]["form_words"]
    return len(value.split()) < 2 or len(words(value)) <= longest


#: Facts that hold the person's own name (JSContact), as good as the one in the entry file.
_NAME_FACTS = ("name", "nickNames", "nicknames", "alternateName", "alternateNames")


class _Copied(Entity):
    """A record of a copy of the store: nothing changes there, so each file is parsed once."""

    def __init__(self, store: Store, key: str, names: list[str]):
        super().__init__(store, key)
        self._names = names
        self._parsed: dict[str, Any] = {}

    def _once(self, what: str, make: Callable[[], Any]) -> Any:
        if what not in self._parsed:
            self._parsed[what] = make()
        return self._parsed[what]

    def __iter__(self) -> Iterator[str]:
        return iter(self._names)

    def _profile(self) -> tuple[dict, str, list[str]]:
        return self._once(ENTRY_FILE, super()._profile)

    def _yaml_list(self, filename: str, key: str) -> tuple[list[dict], list[str]]:
        return self._once(f"{filename} {key}", lambda: Entity._yaml_list(self, filename, key))  # fmt: skip

    def yaml(self, name: str) -> Any:
        """A YAML file, parsed; raises when it cannot be read in full."""
        return self._whole(name)[0]

    def page(self, name: str) -> tuple[dict, str]:
        """``(frontmatter, body)`` of a Markdown file; raises when it cannot be read in full."""
        return self._whole(name)

    def in_full(self, name: str) -> tuple[Any, str, list[str]]:
        """:func:`acquaint.records.read_in_full`, once a file."""
        return self._once(f"file {name}", lambda: read_in_full(name, self.text(name)))

    def _whole(self, name: str) -> tuple[Any, str]:
        data, body, problems = self.in_full(name)
        if problems:
            raise CallerError(_BROKEN_STORE)
        return data, body


def _copy(store: Store) -> dict[str, _Copied]:
    """Every record, from one reading of the store; refused when a record is there that the store cannot see."""
    try:
        copied = store.snapshot()
    except StoreChanged:
        raise CallerError(
            "refused: the store changed while it was read; try again"
        ) from None
    except AcquaintError:
        raise CallerError(_BROKEN_STORE) from None
    files: dict[str, list[str]] = {}
    for path in sorted(copied.files):
        kind, slug, name = [*path.split("/", 2), "", ""][:3]
        if name and not any(part.startswith(".") for part in name.split("/")):
            files.setdefault(f"{kind}/{slug}", []).append(name)
    return {key: _Copied(copied, key, files[key]) for key in copied}


def _checked(entity: _Copied) -> None:
    """Raise when anything that can name this record cannot be read in full: a name missed is a name shown. Lint reports the same list."""
    if naming_problems(entity, read=entity.in_full):
        raise CallerError(_BROKEN_STORE)


@dataclass
class _KnownBy:
    """What names a record, in the terms of :class:`acquaint.redact.Names`; its email and web ``domains``; and the ids it gives (``refs``, each with whether it is an org's or a project's). ``own`` is what the record itself is called. ``titled`` says that it is an org, a project or a group, whose names are titles; anything else is as strict as a person."""

    titled: bool = False
    own: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    given: list[str] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    whole: list[str] = field(default_factory=list)
    loose: list[str] = field(default_factory=list)
    handles: list[str] = field(default_factory=list)
    domains: set[str] = field(default_factory=set)
    refs: list[tuple[str, bool]] = field(default_factory=list)

    def add_name(self, value: str) -> None:
        """What the record is called: every word counts."""
        self.own.append(value)
        self.whole.append(value)
        (self.titles if self.titled else self.names).append(value)

    def add(
        self,
        value: str,
        *,
        handle: bool = False,
        title: bool = False,
        words_count: bool = True,
    ) -> None:
        """An address, a page, a ``handle`` or a name, with the parts of it that identify. A date or a small number names nobody.

        Only the words of a handle (a local part, a piece of a page address) may be plain
        words such as ``dev`` or ``house``; a value with a space in it is a name, whatever
        its field. ``title`` says it is the name of an org or a project.
        """
        value = value.strip()
        if _ISO_TIME.fullmatch(value) or re.fullmatch(r"[\d.,\s]{1,6}", value):
            return
        handle = handle and " " not in value
        if (
            " " in value
        ):  # `Zoe Page <zp@example.org>`: the addresses in it, then the rest
            for found in _ADDRESS_IN_TEXT.findall(value):
                self.add(found, words_count=words_count)
            if (rest := _ADDRESS_IN_TEXT.sub(" ", value).strip(" <>()[],;")) != value:
                return self.add(rest, title=title, words_count=words_count)
        self.whole.append(value)
        value = re.sub(r"^[a-z][\w+-]*:(?!//)(?=\S)", "", value, flags=re.IGNORECASE)
        digits = re.sub(r"\D", "", value)
        if len(digits) >= 7 and not re.search(r"[^\W\d_]{2}", value):
            self.whole.append(digits[-8:])  # with or without the country code
            return
        shared = policy_words("shared_page_words")
        local, at, domain = value.partition("@")
        if at and local and "/" not in value and " " not in value:
            handle = True
            boxes = policy_words("shared_mailboxes")
            parts = [p for p in local.split("+") if p.lower() not in boxes]
            self.domains.add(domain.lower())
        elif re.search(r"[/?#]", value) and " " not in value:
            handle = True
            bare, *more = re.split(r"[?#]", value, maxsplit=1)
            bare = re.sub(r"^[a-z]+://", "", bare, flags=re.IGNORECASE)
            for piece in re.split(r"[?#&=;:~+/\s]+", unquote(more[0]) if more else ""):
                if not set(words(piece)) <= shared:
                    self.handles += [piece] if words_count else []
            parts = [p.lstrip("@~") for p in bare.split("/")]
            if "://" in value or re.search(r"\.[a-z]{2,}$", parts[0].lower()):
                self.domains.add(parts.pop(0).lower().partition(":")[0])
            parts = [p for p in parts if p.lower() not in shared]
        else:
            parts = [value]
        self.whole += [p for p in parts if len(p) > 2]
        if words_count:
            (self.handles if handle else self.titles if title else self.loose).extend(
                parts
            )

    def add_fields(self, value: Any, *, fields_at: int = 1) -> None:
        """Every field of some parsed YAML, by what ``callers.yaml`` says of its key: a name, a handle, the id of a record, or nothing. A key it does not know holds a name, or is one (:func:`_keys_that_name`)."""
        for key, leaf in _fields(value, skip=policy_words("generic_keys") | {"id"}):
            key = _key(key)
            own = self.titled and key in _plain_names()
            title = own or key in policy_words("title_keys")
            if key in policy_words("record_keys"):
                self.add_ref(leaf, title=title)
            elif _is_form(leaf) or key in ("vocabulary", "aka"):
                self.add(leaf, handle=key in policy_words("handle_keys"), title=title)
            else:  # a sentence: what is written with a capital in it
                self.loose += _CAPITALISED.findall(leaf)
        self.add_keys(value, fields_at=fields_at)

    def add_keys(self, value: Any, *, fields_at: int) -> None:
        """The names used as keys in some parsed YAML; one may be the id of a record."""
        for name in _keys_that_name(value, fields_at):
            if re.search(r"[\s@/]", name):
                self.add(name)
            else:
                self.add_ref(name)

    def add_ref(self, ref: str, *, title: bool = False) -> None:
        """What should be the id of a record."""
        kind = re.match(r"(?:project|org|group)s?[:/]", ref.strip().lower())
        self.refs.append((ref, title or bool(kind)))

    def add_title(self, title: str, *, own: bool = False) -> None:
        """The heading of a page, less the words that say what the page is (``Writing card of …``). ``own`` for the page of the record itself."""
        for piece in re.split(r"\s[·|:—–-]\s|:\s", title):
            kept = [w for w in piece.split() if not policy_words("title_words") & set(words(w))]  # fmt: skip
            if kept:
                self.add(" ".join(kept), title=own and self.titled)


def _domain_forms(domain: str) -> tuple[list[str], list[str]]:
    """``(whole, loose)`` forms of a domain: itself and the label that names its owner, or, under a host many people share, what stands before it.

    >>> _domain_forms("www.quillfeather.co.uk"), _domain_forms("zoe.substack.com"), _domain_forms("gmail.com")
    ((['www.quillfeather.co.uk', 'quillfeather.co.uk'], ['quillfeather']), (['zoe.substack.com'], ['zoe']), ([], []))
    """
    labels = domain.strip(".").split(".")
    hosts = policy_words("mail_hosts") | policy_words("shared_page_words")
    for i in range(len(labels) - 1):
        if ".".join(labels[i:]) in hosts:
            return ([domain] if i else []), labels[:i]
    end = 2 if len(labels) > 2 and labels[-2] in policy_words("second_levels") else 1
    named = [label for label in labels[:-end] if label not in hosts]
    return list(dict.fromkeys([domain, ".".join(labels[-end - 1 :])])), named


def _listed_facts(entity: _Copied, file: str = FACTS_FILE) -> list[tuple[str, Any]]:
    """Every fact of a file as written, usable or not (:func:`_checked` made sure the file is a list of facts)."""
    return list(entity.yaml(file)["facts"].items()) if file in entity else []


def _fact_values(fact: Any) -> Iterator[str]:
    return _leaves(fact.get("value") if isinstance(fact, Mapping) else fact)


def _known_by(entity: _Copied) -> _KnownBy:
    """Everything recorded that names an entity, from every file that can hold such a thing (``record_files`` in ``callers.yaml``)."""
    found = _KnownBy(titled=entity.kind in policy_words("title_kinds"))
    slug, _, qualifier = entity.slug.partition("--")
    for name in (slug, entity.name, *entity.aka):
        found.add_name(name)
    if not found.titled:
        found.given = [entity.name, *entity.aka]
    found.whole.append(entity.slug)
    if qualifier:  # `john-smith--example-org`: most often an org's or a project's name
        found.whole.append(qualifier)
        found.titles.append(qualifier)
    found.add_fields(
        {k: v for k, v in entity.meta.items() if k not in ("id", "name", "aka")}
    )
    for name in files_with_names(entity):
        if name.endswith(".md"):
            meta, body = entity.page(name)
            if name != ENTRY_FILE:
                found.add_fields({k: v for k, v in meta.items() if k != "id"})
            titles = [title for _, level, title in headings(body) if level == 1]
            for title in [*titles, *_UNDERLINED_TITLE.findall(body)]:
                found.add_title(title, own=name == ENTRY_FILE)
        elif name not in (
            "rules.yaml",
            FACTS_FILE,
            FACTS_HELD_FILE,
        ):  # below, field by field
            data = entity.yaml(name)
            # a list is the rows of the file, whatever it is called
            lists = [v for v in data.values() if isinstance(v, list)] if isinstance(data, Mapping) else [data]  # fmt: skip
            found.add_fields(lists)
            if isinstance(data, Mapping):
                found.add_fields({k: v for k, v in data.items() if not isinstance(v, list)})  # fmt: skip
    for url in _URL.findall(entity.text("sources.md")):  # where their writing lives
        found.add(url)
    for name, fact in [*_listed_facts(entity), *_listed_facts(entity, FACTS_HELD_FILE)]:
        topic = str(name).split(".")[0]
        if topic in policy_words("generic_facts"):
            continue
        for value in _fact_values(fact):
            if topic in _NAME_FACTS:
                found.add_name(value)
                found.given += [] if found.titled else [value]
            if _is_form(value):
                found.add(
                    value,
                    title=_key(topic) in policy_words("title_keys"),
                    words_count=topic not in policy_words("whole_facts"),
                )
        if isinstance(fact, Mapping):
            found.add_keys(fact.get("value"), fields_at=0)
    for rule in entity.rules:
        for key, value in _fields(rule.get("when")):
            if key in policy_words("record_keys"):
                found.add_ref(value, title=key in policy_words("title_keys"))
        for value in _leaves(
            rule.get("do")
        ):  # a conversation's name often is the project's
            if re.search(r"[:@#]", value) and _is_form(value):
                found.add(value)
    return found


# ------------------------------------------------------------------------ the filter

_ADDRESS_IN_TEXT = re.compile(r"[^\s<>(),;]+@[^\s<>(),;]+|[a-z]+://[^\s<>(),;]+", re.IGNORECASE)  # fmt: skip
_EMAIL = re.compile(r"[^\s<>()\[\]{},;:\"'|/]+@[^\s<>()\[\]{},;:\"'|/@]+")
_HANDLE = re.compile(r"(?<![\w@./])@([\w][\w.-]*)")
#: ``[source: self: "…"]``: who said it, not the record of that name.
_SOURCE_KIND = re.compile(r"(\[\s*source:\s*|^\s*)(self|operator)\b", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s")
_LOG_FILE = re.compile(r"log/\d{4}-\d{2}\.md")
_TAG = re.compile(r"\[[^\]]*\]")
_CAPITALISED = re.compile(r"\b[^\W\d_a-z][\w'’-]+")
_UNDERLINED_TITLE = re.compile(r"^ {0,3}(\S.*)\n {0,3}=+[ \t]*$", re.MULTILINE)
_URL = re.compile(r"\bhttps?://[^\s<>()\[\]\"'|]+", re.IGNORECASE)
#: A label or a seal written as a field in a text, not as a tag: ``- label: red``.
_LABEL_LINE = re.compile(
    r"(?:^|\n)\s*(?:[-*+]\s+)?(?:label|sealed[\s_-]*from)\s*[:=](?!\s*clear\s*(?:\n|$))",
    re.IGNORECASE,
)


def _withheld(row: Any) -> bool:
    """Whether a parsed row, entry or header carries, at any depth, a label other than ``clear``, or a seal: there it is no tag, and it means the same."""
    if isinstance(row, Mapping):
        for key, value in row.items():
            name = re.sub(r"[\s-]+", "_", str(key).strip().lower())
            if name == "label" and str(value).strip().lower() not in OPEN_LABELS:
                return True
            if name == "sealed_from" and value not in (None, "", [], {}):
                return True
        return any(map(_withheld, row.values()))
    return isinstance(row, (list, tuple)) and any(map(_withheld, row))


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
            or _LABEL_LINE.search(text)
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
        if _withheld(value):
            return False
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
    everyone = _copy(store)
    for entity in everyone.values():
        _checked(entity)
    records = frozenset(records)
    allowed = {k: e for k, e in everyone.items() if e.ref in records and not _marked(e)}
    ids = _ids(everyone.values())

    known, org_domains = _KnownBy(), set()
    for key, entity in everyone.items():
        about = _known_by(entity)
        # an id nobody made a record for still names somebody
        for ref, title in about.refs:
            if ref.strip().lower().lstrip("@") not in ids:
                known.add(re.split(r"[:/]", ref.strip())[-1], title=title)
        if key not in allowed:
            for name in ("own", "names", "given", "titles", "whole", "loose", "handles"):
                getattr(known, name).extend(getattr(about, name))
            (org_domains if about.titled else known.domains).update(about.domains)
    theirs = [e.name for e in allowed.values()]
    # an allowed record named in a hidden one (its owner, say) is still allowed
    public = Names([*theirs, *(e.slug for e in allowed.values())], exact=True)
    called = Names(known.own, exact=True)
    whole = [w for w in known.whole if w not in public or w in called]
    spared = public.forms - called.forms
    refs = frozenset(
        form
        for e in allowed.values()
        for form in (e.ref, e.key, f"{e.kind_dir}:{e.slug}")
    )

    hidden_names = Names(
        whole,
        known.names,
        given=known.given,
        titles=known.titles,
        loose=known.loose,
        handles=known.handles,
        but=spared,
    )

    def builder(*hidden: Names) -> _Builder:
        return _Builder(
            hidden=hidden,
            others=[n for n in theirs if len(words(n)) > 1 and n not in called],
            records=refs,
            kinds={e.kind for e in everyone.values()},
            ids=ids,
            today=today,
        )

    def addresses(built: _Builder) -> set[str]:
        return set().union(*(built.own_addresses(k, e) for k, e in allowed.items()))

    # a mail domain names its owner, unless an allowed record has an address there as well
    shared = {a.partition("@")[2] for a in addresses(builder(hidden_names))}
    # one that an org or a project gives as its own is a title, whoever has an address there
    titled = [_domain_forms(domain) for domain in org_domains - shared]
    forms = [_domain_forms(domain) for domain in known.domains - org_domains - shared]
    built = builder(
        hidden_names,
        Names(
            [w for whole, _ in [*forms, *titled] for w in whole],
            handles=[label for _, labels in forms for label in labels],
            title_handles=[label for _, labels in titled for label in labels],
            but=spared,
        ),
    )
    shown_addresses = addresses(built)
    files: dict[str, str] = {}
    for key, entity in allowed.items():
        files |= built.files_of(key, entity, shown_addresses)
    return View(Store(files=files, self_id=store.self_id), built.not_shown)


def hiding_words(store: Store) -> list[dict[str, Any]]:
    """The words of names that would hide the most lines, for the operator to know before listing records: ``[{"word", "lines", "records"}]``, the worst first.

    ``lines`` counts the lines of the other records that have the word, all of which go when
    ``records`` are not on a caller's list. Empty when no caller is set up, or when the store
    cannot be read in full (lint says why).
    """
    try:
        if not config_path().with_name(CALLERS_FILE).exists():
            return []
        everyone = _copy(store)
        for entity in everyone.values():
            _checked(entity)
    except (OSError, CallerError):
        return []
    named: dict[str, list[str]] = {}
    for key, entity in everyone.items():
        about = _known_by(entity)
        labels = [label for d in about.domains for label in _domain_forms(d)[1]]
        looked_for = Names(
            about.whole,
            about.names,
            titles=about.titles,
            loose=about.loose,
            handles=[*about.handles, *([] if about.titled else labels)],
            title_handles=labels if about.titled else (),
        )
        for word in looked_for.words_in_any_case:
            named.setdefault(word, []).append(key)
    lines: Counter = Counter()
    for key, entity in everyone.items():
        for name in entity:
            if name in (ENTRY_FILE, *SOURCED_FILES) or _LOG_FILE.fullmatch(name):
                for _, line, _ in visible_lines(entity[name]):
                    for word in named.keys() & {s for w in words(line) for s in singulars(w)}:  # fmt: skip
                        lines[word] += key not in named[word]
    most = data_yaml("callers.yaml")["limits"]["words_listed"]
    worst = sorted(((n, word) for word, n in lines.items() if n), key=lambda x: (-x[0], x[1]))  # fmt: skip
    return [{"word": w, "lines": n, "records": named[w]} for n, w in worst[:most]]


def _ids(entities: Iterable[Entity]) -> dict[str, str | None]:
    """Every way to write the id of a record, and the record's reference; ``None`` for one that says no record."""
    found: dict[str, str | None] = dict.fromkeys(("me", "self", "operator", "*", ""))
    for entity in entities:
        forms = (entity.ref, entity.key, f"{entity.kind_dir}:{entity.slug}")
        found |= dict.fromkeys(forms, entity.ref)
        # a bare id that two records have does not say which
        found[entity.slug] = None if entity.slug in found else entity.ref
    return found


class _Builder:
    """Writes the cleaned files of allowed records, counting what it leaves out."""

    def __init__(
        self,
        *,
        hidden: tuple[Names, ...],
        others: list[str],
        records: frozenset[str],
        kinds: Iterable[str],
        ids: Mapping[str, str | None],
        today: str,
    ):
        self.not_shown: Counter = Counter()
        self._others = others
        self._records, self._kinds, self._today = records, kinds, today
        self._hidden, self._ids = hidden, ids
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
        withheld = self._facts(entity)[1] + self._held_identities(entity)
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
            if (
                value
                and not _withheld(identity)
                and all(judge.shows(v) for v in row.values() if v is not None)
            ):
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
        judge = self._filter(own, addresses, withheld + self._held_identities(entity))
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
        for name in ("style.md", "views.md"):
            if name not in entity:
                continue
            meta, body = entity.page(name)
            if _withheld(meta):  # a label on the page is about all of it
                self.not_shown[key] += 1
                continue
            meta = {k: v for k, v in meta.items() if k in ("ai_tolerance", "disclosure") and judge.shows_all(v)}  # fmt: skip
            text = self._markdown(key, judge, body)
            files[name] = join_frontmatter(meta, text) if name == "style.md" else text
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
            target = self._ids.get(str(link.get("to") or "").strip().lower())
            row = {k: link[k] for k in ("relation", "role", "since", "until") if link.get(k)}  # fmt: skip
            if target in self._records and not _withheld(link) and judge.shows_all(row):
                rows.append({"to": target, **row})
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
        others = [f for n, f in _listed_facts(entity) if n not in clear]
        others += [f for _, f in _listed_facts(entity, FACTS_HELD_FILE)]
        values = _KnownBy()
        for fact in others:
            for value in _fact_values(fact):
                if len(compact(value)) > 3:
                    values.add(value, words_count=False)
        return clear, values.whole, len(others)

    @staticmethod
    def _held_identities(entity: Entity) -> list[str]:
        """The identities with a label or a seal, as they may be written: held back in a sentence too."""
        values = _KnownBy()
        for identity in filter(_withheld, entity.identities):
            values.add(str(identity.get("value") or ""), words_count=False)
        return values.whole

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
            if from_caller(entry) is not None:
                continue
            if not _withheld(entry) and all(
                judge.shows(value) for value in entry.values()
            ):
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
    (
        "an address or a handle",
        r"@|[(\[{]\s*(?:at|dot)\s*[)\]}]|\bat\b.{1,60}\bdot\b"
        r"|[(\[{]\s*a\s*[)\]}].{1,60}[(\[{]\s*d\s*[)\]}]",
    ),
    (
        "a link",
        r"://|\b\d{1,3}(?:\.\d{1,3}){3}\b|\bwww\.|\b(?:mailto|tel|sms|https?|ftp|file|data|javascript):",
    ),
    ("a link, a file name or a handle", r"\b[\w-]+\.[a-z]{2,}\b|\b[a-z][\w-]*:[^\s]"),
    ("a phone number", r"\d(?:[\W_]{0,3}\d){6,}"),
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
    (
        "an account on a service",
        r"\b(?:user\s?name|handle|nick\s?name|screen name)\b|\b(?:is|as|am|under|add|find|dm|message|ping|called|named)\s+\S+\s+"
        r"(?:on|at|via|in)\s+(?:telegram|whatsapp|signal|discord|slack|skype|wechat|instagram|facebook|messenger|"
        r"twitter|x|bluesky|mastodon|linkedin|github|tiktok|snapchat|viber|line|matrix|threema|reddit)\b",
    ),
    ("markup or a tag", r"[\[\]<>{}`]"),
)


def doubtful_text(text: str) -> str | None:
    """What in ``text`` an outside caller may not have recorded, or ``None``: patterns tuned to refuse when in doubt.

    They stop the plain cases only. What holds for the rest is that a caller's note is kept
    apart, quoted and marked unverified wherever the operator's agents read it.
    """
    if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp") for c in text):
        return "a control or invisible character"
    for reading in (text, html.unescape(unquote(text))):
        if UNREADABLE in reading:
            return "a character that stands for unreadable bytes"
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
    for hidden in ("lint", "digests", "warnings", "caller_notes"):
        brief.pop(hidden, None)
    return {**brief, "not_shown": left_out}


def _note(count: int) -> str:
    if not count:
        return "\n"
    return f"\n\n({count} item{'s' if count > 1 else ''} on record not shown to this caller; what looks missing above may be among them.)\n"


def _unreviewed(entity: Entity) -> Counter:
    """How many notes each caller left since the operator last went through the log (:func:`acquaint.records.reviewed_through`)."""
    seen = reviewed_through(entity.meta)
    return Counter(
        caller
        for name in entity
        if _LOG_FILE.fullmatch(name)
        for e in parse_log(entity[name])
        if (caller := from_caller(e)) is not None and log_place(name, e["id"]) > seen
    )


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

    def has_room(record: Entity) -> None:
        limits = data_yaml("callers.yaml")["limits"]
        left = _unreviewed(record)
        if (
            left[caller.name] >= limits["unreviewed_notes"]
            or left.total() >= limits["unreviewed_notes_in_all"]
        ):
            raise CallerError(
                "refused: this record takes no more notes from callers until the operator reviews those it has"
            )

    append_observation(
        Store(),
        entity.ref,
        text,
        kind="observation",
        source=f"caller {caller.name}, not verified",
        via=f"{CALLER_VIA}{caller.name}",
        check=has_room,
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
