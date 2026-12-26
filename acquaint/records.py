"""The text formats acquaint stores, as pure functions: frontmatter, sections, items, source tags, slugs, log entries.

Nothing here touches a filesystem. A record is text in and data out, so the same
rules hold whether the text came from disk, a ``dict`` or a remote store. Every parser
accepts ``\\r\\n`` line endings and a leading byte-order mark, because a store edited on
Windows will have them.

The formats are deliberately hand-editable Markdown: YAML frontmatter for what a
machine looks up, ``## Sections`` of items for what a person writes, and an inline
``[source: …]`` tag on every item that states a preference, a view or a rule (beside it, a
fact may carry ``[label: …]`` and ``[sealed-from: …]``, read by the same tag reader). Sections,
items and code blocks follow CommonMark's rules closely enough that what a reader sees
as one line under a heading is what the lint checks.

>>> slugify("Ada Lovelace")
'ada-lovelace'
>>> meta, body, errors = split_frontmatter("\\ufeff---\\r\\nname: Ada\\r\\n---\\r\\n## Who\\r\\n- a mathematician\\r\\n")
>>> meta, list(sections(body)), errors
({'name': 'Ada'}, ['Who'], [])
>>> source_problem("- Prefers email. [source: https://example.org/thread/1]") is None
True
>>> source_problem("- Prefers email. [source: 11th September 2026]")
'a date alone is not a source'
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

import yaml

__all__ = [
    "CALLER_VIA",
    "NONE_LOCATED",
    "from_caller",
    "blank_frontmatter",
    "disclosed_refs",
    "map_seals",
    "dump_yaml",
    "fact_tags",
    "format_log_entry",
    "item_blocks",
    "headings",
    "section_spans",
    "visible_lines",
    "items",
    "join_frontmatter",
    "ReadWrong",
    "rows_read_wrong",
    "KeyBeside",
    "keys_beside",
    "load_yaml",
    "load_yaml_audited",
    "log_place",
    "next_log_id",
    "reviewed_through",
    "normalize_newlines",
    "normalize_title",
    "parse_log",
    "read_in_full",
    "sectioned_items",
    "sections",
    "slugify",
    "source_kind",
    "source_problem",
    "source_refs",
    "split_frontmatter",
    "tags",
]

_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\n(?P<yaml>.*?)\n---[ \t]*(?:\n|\Z)(?P<body>.*)\Z", re.S
)
_HEADING_RE = re.compile(r"^ {0,3}(?P<hashes>#{1,6})[ \t]+(?P<title>.*?)[ \t]*$")
_BULLET_RE = re.compile(r"^(?P<indent>[ \t]*)(?:[-*+]|\d{1,3}[.)])[ \t]+(?P<text>\S.*)$")
_THEMATIC_BREAK_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_FENCE_RE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
#: The inline tags a fact line may carry: its source, and the label and seals of what it says.
_TAG_RE = re.compile(r"\[(?P<name>source|label|sealed-from):\s*(?P<value>[^\]]*)\]", re.I)
#: Anything that starts like a label or seal tag, so a misspelt one is reported instead of ignored.
_FACT_TAG_LIKE_RE = re.compile(
    r"\[\s*(?P<name>label|sealed[\s_-]*from)\b(?P<rest>[^\[\]\n]*)(?P<close>\])?", re.I
)
_TAG_LABEL_RE = re.compile(r"[\w+-]+")
_TAG_ID_RE = re.compile(r"(?:[a-z]+:)?[a-z0-9][a-z0-9-]*")
#: Quoted words, with at least one word character inside: straight or curly double quotes,
#: curly single quotes, or straight single quotes that open after a non-word character (so
#: the apostrophes in "it's what they're like" are not quotes, and 'don't email me' is one).
_QUOTE_RE = re.compile(
    r"\"[^\"\n]*\w[^\"\n]*\"|“[^”\n]*\w[^”\n]*”|‘[^’\n]*\w[^’\n]*’|(?<!\w)'[^\n]*\w[^\n]*'(?!\w)"
)
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_WEEKDAY = r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
_TIMESTAMP_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[t ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?(?:z|[+-]\d{2}:?\d{2})?",
    re.I,
)
#: Everything a date, a time or "observed last Tuesday" can be made of; a reference made only of these is date-only.
_DATE_NOISE_RE = re.compile(
    rf"\b(?:{_MONTH}|{_WEEKDAY}|observed|seen|noted|on|in|at|around|circa|ca|about|of|the|am|pm|utc|gmt|q[1-4]"
    r"|last|next|this|past|yesterday|today|tomorrow|ago|recently|earlier|day|days|week|weeks|month|months"
    r"|year|years|morning|afternoon|evening|night)\b|(?<=\d)(?:st|nd|rd|th)\b|[\d\s\-/.:,+]",
    re.I,
)
#: References that say "I have no source" without saying that you looked.
_PLACEHOLDER_RE = re.compile(
    r"^(?:unknown|unsure|not sure|todo|to do|tbd|tbc|n/?a|none|no source|source needed|citation needed|inferred|"
    r"inference|guess(?:ed)?|assum(?:ed|ption)|various|misc|see above|xxx|\?+|-+)(?:\b|$)",
    re.I,
)
_LOG_HEADING_RE = re.compile(
    r"^##[ \t]+(?P<id>e\d+)[ \t]*[·|–—-][ \t]*(?P<date>\S+)[ \t]*[·|–—-][ \t]*(?P<kind>\S+)[ \t]*$",
    re.M,
)
_LOG_ID_RE = re.compile(r"^##[ \t]+e(\d+)\b", re.M)
_LOG_FIELD_RE = re.compile(r"^-[ \t]+(?P<key>[a-z_]+):[ \t]*(?P<value>.*)$")
_NEEDS_ESCAPE_RE = re.compile(r"[-*+#>\\]|\d{1,3}[.)]\s")

#: The words that say "no primary source was found", out loud.
NONE_LOCATED = ("none located", "no primary source located", "no source located")


# --------------------------------------------------------------------------- basics


def normalize_newlines(text: str) -> str:
    """``\\r\\n`` and lone ``\\r`` as ``\\n``, without a leading byte-order mark.

    >>> normalize_newlines("\\ufeffa\\r\\nb\\rc")
    'a\\nb\\nc'
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text[1:] if text.startswith("﻿") else text


def normalize_title(title: str) -> str:
    """A heading as written, minus decoration: closing ``#``s, a trailing colon, typographic apostrophes, extra space.

    >>> normalize_title("  Don’t:  ## ")
    "Don't"
    """
    title = title.replace("’", "'").replace("‘", "'")
    title = re.sub(r"[ \t]+#+[ \t]*$|^#+[ \t]*$", "", title)
    return re.sub(r"\s+", " ", title).strip().rstrip(":").strip()


def slugify(name: str, *, qualifier: str | None = None) -> str:
    """A readable, ASCII-folded, lowercase id: ``given-family``, plus ``--qualifier`` on a collision.

    >>> slugify("Zoë Ångström")
    'zoe-angstrom'
    >>> slugify("John Smith", qualifier="Example Org")
    'john-smith--example-org'
    """

    def fold(text: str) -> str:
        ascii_text = (
            unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
        )
        return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")

    slug = fold(name)
    if not slug:
        raise ValueError(f"cannot make an id from {name!r}: no letters or digits")
    if qualifier:
        qualified = fold(qualifier)
        if not qualified:
            raise ValueError(
                f"cannot use {qualifier!r} as a qualifier: no letters or digits"
            )
        slug = f"{slug}--{qualified}"
    return slug


# ---------------------------------------------------------------------------- YAML


class _Loader(yaml.SafeLoader):
    """A safe loader that keeps dates as the strings a person typed (so results stay JSON-ready)."""


_Loader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if not tag.endswith(":timestamp")]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def _plain(value: Any) -> Any:
    """Only what JSON can carry: sets become sorted lists, bytes become text, anything else a string."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(v) for v in value), key=str)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


class _AuditLoader(_Loader):
    """Notes every mapping key that is not text or that appears twice once merges are resolved (plain parsing keeps the last, silently)."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.key_problems: list[tuple[str, str]] = []

    def construct_mapping(self, node: Any, deep: bool = False) -> dict:
        if isinstance(node, yaml.MappingNode):
            self.flatten_mapping(node)
            seen: set[str] = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=True)
                if not isinstance(key, str):
                    self.key_problems.append(("non-text", str(key)))
                elif key in seen:
                    self.key_problems.append(("duplicate", key))
                seen.add(key if isinstance(key, str) else repr(key))
        return super().construct_mapping(node, deep)


def load_yaml_audited(text: str) -> tuple[Any, list[str], list[tuple[str, str]]]:
    """:func:`load_yaml`, plus ``(kind, key)`` for each key that is not text (``non-text``) or is repeated in one mapping (``duplicate``).

    >>> data, errors, odd = load_yaml_audited("a: 1\\na: 2\\n1: x\\n")
    >>> odd
    [('duplicate', 'a'), ('non-text', '1')]
    """
    loader = _AuditLoader(normalize_newlines(text))
    try:
        try:
            data = loader.get_single_data()
        finally:
            loader.dispose()
        return _plain(data), [], loader.key_problems
    except Exception as error:  # noqa: BLE001 - see _unparsed
        return None, [_unparsed(error)], []


def _unparsed(error: Exception) -> str:
    """What to say of a file that is no YAML. Not only a ``YAMLError``: a wrong tag (``!!int x``) or a list inside itself raises whatever the constructor does."""
    return f"YAML did not parse: {' '.join(str(error).split())}"


_MERGE_TAG = "tag:yaml.org,2002:merge"


class ReadWrong(NamedTuple):
    """One place where a YAML file is read otherwise than it is written: the key, what is
    wrong, and for a number the two ways to read it (``typed``, ``read``)."""

    key: str
    message: str
    typed: str | None = None
    read: str | None = None


def _merges(mapping: Any) -> Iterator[list[Any]]:
    """The mappings that each ``<<`` of a mapping node merges into it."""
    for key, value in mapping.value:
        if key.tag == _MERGE_TAG:
            several = isinstance(value, yaml.SequenceNode)
            yield [
                m
                for m in (value.value if several else [value])
                if isinstance(m, yaml.MappingNode)
            ]


def _with_merged(node: Any) -> list[Any]:
    """A mapping node and every one it merges, however deep; nothing for another node."""
    found, seen, waiting = [], set(), [node]
    while waiting:  # no recursion: a chain of merges may be long, or a circle
        at = waiting.pop()
        if isinstance(at, yaml.MappingNode) and id(at) not in seen:
            seen.add(id(at))
            found.append(at)
            waiting += [m for merged in _merges(at) for m in merged]
    return found


def _pairs(mapping: Any) -> list[tuple[str, Any]]:
    return [(k.value, v) for k, v in mapping.value if isinstance(k, yaml.ScalarNode)]


def _tops_and_entries(text: str, rows: str) -> tuple[list[Any], list[Any]]:
    """The mapping a YAML file holds with what it merges, and the entries under ``rows`` (or of a bare list), as nodes."""
    root = yaml.compose(normalize_newlines(text), Loader=_Loader)
    tops = _with_merged(root)
    lists = [v for top in tops for key, v in _pairs(top) if key == rows] or [root]
    return tops, [
        row for node in lists if isinstance(node, yaml.SequenceNode) for row in node.value
    ]


def rows_read_wrong(text: str, rows: str, keys: tuple[str, ...]) -> list[ReadWrong]:
    """Where a YAML file of ``rows`` is read otherwise than it is written, without an error.

    That is a key there twice in one mapping, at the top or in a row (the last is kept);
    a list of merges (``<<``) that disagree on one of ``keys`` (the first is kept); and,
    under one of ``keys``, a number that is not kept as it was typed, or a word that is
    read as nothing. What a merge brings in is looked at too, but not what a row overrides:
    that is what a merge is for. The text must parse.

    >>> [w.message for w in rows_read_wrong("rows:\\n- {a: 1, a: 2}\\n- {b: {c: 1, c: 2}}\\nrows: []\\n", "rows", ("a",))]
    ["it says 'rows' twice in one place", "it says 'a' twice in one place"]
    >>> [w.message for w in rows_read_wrong("x: &x {a: 1}\\nrows:\\n- {<<: *x, a: 0123}\\n", "rows", ("a",))]
    ['0123 is read as 83; quote it']
    """

    def twice(mapping: Any) -> Iterator[ReadWrong]:
        for key, times in Counter(key for key, _ in _pairs(mapping)).items():
            if times > 1:
                yield ReadWrong(key, f"it says {key!r} twice in one place")

    def disagreeing(mapping: Any, wanted: tuple[str, ...]) -> Iterator[ReadWrong]:
        own = {key for key, _ in _pairs(mapping)}
        for merged in _merges(mapping):
            if len(merged) < 2:
                continue
            said: dict[str, set[Any]] = {key: set() for key in wanted if key not in own}
            for at in (at for m in merged for at in _with_merged(m)):
                for key, value in _pairs(at):
                    if key in said:
                        is_text = isinstance(value, yaml.ScalarNode)
                        said[key].add(value.value if is_text else id(value))
            for key, values in said.items():
                if len(values) > 1:
                    yield ReadWrong(key, f"it merges more than one {key!r}")

    def retyped(mapping: Any) -> Iterator[ReadWrong]:
        for key, value in _pairs(mapping):
            if key not in keys or not isinstance(value, yaml.ScalarNode):
                continue
            typed, kind = value.value, value.tag.rpartition(":")[2]
            if kind == "null" and typed.isalpha():
                yield ReadWrong(key, f"{typed} is read as nothing; quote it")
            elif kind in ("int", "float"):
                read = str(load_yaml(typed)[0])
                if typed != read:
                    message = f"{typed} is read as {read}; quote it"
                    yield ReadWrong(key, message, typed, read)

    @functools.cache  # many rows may merge one long chain: each mapping is judged once
    def wrong_in(mapping: Any) -> tuple[ReadWrong, ...]:
        return (*twice(mapping), *disagreeing(mapping, keys), *retyped(mapping))

    tops, entries = _tops_and_entries(text, rows)
    found = []
    for top in tops:
        found += [*twice(top), *disagreeing(top, (rows,))]
    for entry in entries:
        mappings = _with_merged(entry)
        overridden = {key for key, _ in _pairs(entry)} - {"<<"} if mappings else set()
        for mapping in mappings:
            found += [
                wrong
                for wrong in wrong_in(mapping)
                if mapping is entry or wrong.key not in overridden
            ]
    return found


class KeyBeside(NamedTuple):
    """A key beside the rows of a YAML file: its own text and every one under it, as they
    were typed (what an earlier key held already is left out), and whether a row merges what
    it holds (then it is a template, and read there)."""

    key: str
    texts: tuple[str, ...]
    merged: bool


def keys_beside(text: str, rows: str) -> list[KeyBeside]:
    """What a YAML file of ``rows`` holds under other keys. The text must parse.

    >>> keys_beside("rows: []\\nolder: {github: [ada, 0123]}\\n", "rows")
    [KeyBeside(key='older', texts=('older', 'github', 'ada', '0123'), merged=False)]
    """
    tops, entries = _tops_and_entries(text, rows)
    in_rows = {id(at) for entry in entries for at in _with_merged(entry)}
    found, seen = [], set()
    for top in tops:
        for key, value in top.value:
            if key.tag == _MERGE_TAG or key.value == rows:
                continue
            held = [value, *(value.value if isinstance(value, yaml.SequenceNode) else ())]
            merged = any(id(node) in in_rows for node in held)
            texts, waiting = [], [value, key]
            while waiting:  # no recursion: a list may hold itself
                at = waiting.pop()
                if id(at) in seen:
                    continue
                seen.add(id(at))
                if isinstance(at, yaml.ScalarNode):
                    texts.append(at.value)
                elif isinstance(at, yaml.MappingNode):
                    waiting += reversed([node for pair in at.value for node in pair])
                else:
                    waiting += reversed(at.value)
            found.append(KeyBeside(str(key.value), tuple(texts), merged))
    return found


def load_yaml(text: str) -> tuple[Any, list[str]]:
    """Parse YAML into JSON-ready data, returning ``(data, errors)`` instead of raising: these files are hand-edited.

    >>> load_yaml("a: [1, 2]\\nb: !!set {x: null}")
    ({'a': [1, 2], 'b': ['x']}, [])
    >>> data, errors = load_yaml("a: [1, 2")
    >>> data, bool(errors)
    (None, True)
    """
    try:
        return _plain(yaml.load(normalize_newlines(text), Loader=_Loader)), []
    except Exception as error:  # noqa: BLE001 - see _unparsed
        return None, [_unparsed(error)]


class _Dumper(yaml.SafeDumper):
    """Block style for mappings; lists of plain scalars inline, as a person would type them."""


def _represent_list(dumper: yaml.SafeDumper, data: list) -> yaml.Node:
    scalars = all(
        isinstance(item, (str, int, float, bool)) or item is None for item in data
    )
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=scalars)


_Dumper.add_representer(list, _represent_list)


def dump_yaml(data: Any) -> str:
    """Write YAML the way a person would: keys in order, short lists inline, unicode kept.

    >>> print(dump_yaml({"name": "Ada", "aka": ["Ada", "Lovelace"], "links": [{"to": "org:x"}]}), end="")
    name: Ada
    aka: [Ada, Lovelace]
    links:
    - to: org:x
    """
    return yaml.dump(
        data,
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=1000,
    )


# --------------------------------------------------------------------- frontmatter


def has_frontmatter(text: str) -> bool:
    """Whether a page opens with a ``---`` header, whatever is in it.

    >>> has_frontmatter("---  \\nname: [\\n---\\n"), has_frontmatter("- a line\\n")
    (True, False)
    """
    return _FRONTMATTER_RE.match(normalize_newlines(text)) is not None


def split_frontmatter(text: str) -> tuple[dict, str, list[str]]:
    """Split ``---`` YAML frontmatter from a Markdown body: ``(meta, body, errors)``.

    A malformed header degrades to empty metadata plus an error, never an exception,
    so one bad hand edit cannot take down lookups of every other record.

    >>> split_frontmatter("no frontmatter here")
    ({}, 'no frontmatter here', ['no --- frontmatter block at the top of the file'])
    """
    text = normalize_newlines(text)
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text, ["no --- frontmatter block at the top of the file"]
    meta, errors = load_yaml(match.group("yaml"))
    if errors:
        return {}, match.group("body"), errors
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        return {}, match.group("body"), ["frontmatter is not a mapping of keys to values"]
    return meta, match.group("body"), []


def read_in_full(name: str, text: str) -> tuple[Any, str, list[str]]:
    """A YAML file, or a Markdown file with its frontmatter if it has one, as ``(data, body, problems)``: any problem means that something written there is not in ``data``.

    >>> read_in_full("views.md", "---\\nlabel: red\\nlabel: clear\\n---\\n- x\\n")
    ({'label': 'clear'}, '- x\\n', ["the key 'label' is there twice, and only the last is read"])
    >>> read_in_full("views.md", "- x\\n"), read_in_full("links.yaml", "links: [")[2] != []
    (({}, '- x\\n', []), True)
    """
    text = normalize_newlines(text)
    header, body, problems = text, "", []
    if name.endswith(".md"):
        match = _FRONTMATTER_RE.match(text)
        if not match:
            begun = text.startswith("---\n") and "\n---" in text[3:]
            return {}, text, ["the frontmatter does not parse"] if begun else []
        header, body = match.group("yaml"), match.group("body")
    data, problems, odd = load_yaml_audited(header)
    if "\ufffd" in header:
        problems = [*problems, "not valid UTF-8"]
    problems += [
        f"the key {key!r} is there twice, and only the last is read"
        for kind, key in odd
        if kind == "duplicate"
    ]
    if name.endswith(".md"):
        data = {} if data is None else data
        if not isinstance(data, dict):
            return {}, body, [*problems, "frontmatter is not a mapping of keys to values"]
    return data, body, problems


def join_frontmatter(meta: dict, body: str) -> str:
    """The inverse of :func:`split_frontmatter`.

    >>> join_frontmatter({"name": "Ada"}, "## Who\\n")
    '---\\nname: Ada\\n---\\n\\n## Who\\n'
    """
    return f"---\n{dump_yaml(meta)}---\n\n{body.lstrip()}"


def blank_frontmatter(text: str) -> str:
    """The text with its frontmatter lines emptied, so line numbers still match the file.

    >>> blank_frontmatter("---\\nname: Ada\\n---\\nbody\\n")
    '\\n\\n\\nbody\\n'
    """
    text = normalize_newlines(text)
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return text
    return "\n" * text[: match.start("body")].count("\n") + match.group("body")


# --------------------------------------------------------------- sections and items


def _lines(text: str) -> Iterator[tuple[int, str, bool]]:
    """``(number, line, in_code)`` for every line, with HTML comments blanked.

    A fence opens with three or more backticks or tildes and closes only with a line of
    the same character, at least as long, and nothing else on it.
    """
    visible = _COMMENT_RE.sub(
        lambda m: "\n" * m.group(0).count("\n"), normalize_newlines(text)
    )
    fence: tuple[str, int] | None = None
    for number, line in enumerate(visible.split("\n"), start=1):
        found = _FENCE_RE.match(line)
        if fence is None:
            if found and not (
                found.group("fence")[0] == "`" and "`" in found.group("info")
            ):
                fence = (found.group("fence")[0], len(found.group("fence")))
                yield number, line, True
            else:
                yield number, line, False
            continue
        marker = found.group("fence") if found else ""
        if (
            marker
            and marker[0] == fence[0]
            and len(marker) >= fence[1]
            and not found.group("info").strip()
        ):
            fence = None
        yield number, line, True


def sections(body: str) -> dict[str, str]:
    """``## Title`` blocks of a Markdown body, in order, as ``{normalized title: text}``.

    A ``#`` heading ends the current section; deeper headings stay inside it; headings
    inside fenced code and HTML comments are not headings (and comments are left out).

    >>> sections("intro\\n## Who\\nAda\\n### Detail\\nmore\\n# Aside\\nnot in Who\\n## Now:\\n- busy\\n")
    {'Who': 'Ada\\n### Detail\\nmore\\n', 'Now': '- busy\\n'}
    """
    result: dict[str, list[str]] = {}
    title: str | None = None
    for _, line, in_code in _lines(body):
        heading = None if in_code else _HEADING_RE.match(line)
        if heading and len(heading.group("hashes")) <= 2:
            title = (
                normalize_title(heading.group("title"))
                if len(heading.group("hashes")) == 2
                else None
            )
            if title is not None:
                result.setdefault(title, [])
        elif title is not None:
            result[title].append(line)
    return {
        t: ("\n".join(lines).strip("\n") + "\n") if "".join(lines).strip() else ""
        for t, lines in result.items()
    }


def headings(text: str) -> list[tuple[int, int, str]]:
    """``(line, level, normalized title)`` for every real heading: not in a code fence or an HTML comment.

    >>> headings("## Who:\\n```\\n## Not\\n```\\n  ### Detail ###\\n")
    [(1, 2, 'Who'), (5, 3, 'Detail')]
    """
    found = []
    for number, line, in_code in _lines(text):
        match = None if in_code else _HEADING_RE.match(line)
        if match:
            found.append(
                (
                    number,
                    len(match.group("hashes")),
                    normalize_title(match.group("title")),
                )
            )
    return found


def section_spans(body: str) -> dict[str, tuple[int, int]]:
    """``{title: (heading line, first line after the section)}`` for each ``##`` section, read as :func:`sections` reads it.

    A ``#`` or ``##`` heading ends a section; deeper ones stay inside it. The first of a repeated title wins.

    >>> section_spans("intro\\n## Who\\nAda\\n### Detail\\n# Aside\\n## Now:\\n- busy\\n")
    {'Who': (2, 5), 'Now': (6, 9)}
    """
    marks = headings(body)
    total = len(normalize_newlines(body).split("\n"))
    spans: dict[str, tuple[int, int]] = {}
    for index, (number, level, title) in enumerate(marks):
        if level != 2 or title in spans:
            continue
        end = next((n for n, lvl, _ in marks[index + 1 :] if lvl <= 2), total + 1)
        spans[title] = (number, end)
    return spans


def visible_lines(text: str) -> list[tuple[int, str, bool]]:
    """``(number, line, in_code)`` for every line of ``text``, HTML comments blanked and fences marked: the reading every lint rule uses."""
    return list(_lines(text))


def item_blocks(text: str) -> list[tuple[str | None, int, int, str]]:
    """``(section, first_line, last_line, item)`` for every item of a Markdown document.

    An item is one bullet (``-``, ``*``, ``+``, ``1.``) at any depth, together with the
    wrapped lines under it, or a paragraph. A nested bullet is an item of its own, so it
    needs its own source. Blank lines, headings, thematic breaks, HTML comments and fenced
    code are not items. ``section`` is the enclosing ``##`` title (normalized), ``None``
    before the first one or after a ``#`` heading. Blank the frontmatter first
    (:func:`blank_frontmatter`) if the text has one.
    """
    found: list[tuple[str | None, int, int, str]] = []
    section: str | None = None
    current: list | None = None

    def close() -> None:
        nonlocal current
        if current is not None:
            found.append((current[0], current[1], current[2], " ".join(current[3])))
        current = None

    for number, line, in_code in _lines(text):
        if in_code or not line.strip() or _THEMATIC_BREAK_RE.match(line):
            close()
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            close()
            depth = len(heading.group("hashes"))
            if depth == 2:
                section = normalize_title(heading.group("title"))
            elif depth == 1:
                section = None
            continue
        bullet = _BULLET_RE.match(line)
        if bullet:
            close()
            current = [section, number, number, [bullet.group("text").strip()]]
        elif current is not None:
            current[2] = number
            current[3].append(line.strip())
        else:
            current = [section, number, number, [line.strip()]]
    close()
    return found


def sectioned_items(text: str) -> list[tuple[str | None, int, str]]:
    """``(section, line, item)`` for every item: see :func:`item_blocks`.

    >>> sectioned_items(blank_frontmatter("---\\nname: Ada\\n---\\n# Ada\\n## Write to them:\\n- Short. [source: operator]\\n### Detail\\n- More.\\n"))
    [('Write to them', 6, 'Short. [source: operator]'), ('Write to them', 8, 'More.')]
    """
    return [(section, first, item) for section, first, _, item in item_blocks(text)]


def items(text: str) -> list[tuple[int, str]]:
    """``(line, item)`` for every item: each bullet with its wrapped lines, or a paragraph.

    >>> doc = "- one\\n  continued\\n  - nested\\n\\nA paragraph\\nwrapped.\\n```\\n- code, not an item\\n```\\n+ two\\n3. three\\n"
    >>> items(doc)
    [(1, 'one continued'), (3, 'nested'), (5, 'A paragraph wrapped.'), (10, 'two'), (11, 'three')]
    """
    return [(first, item) for _, first, _, item in item_blocks(text)]


# --------------------------------------------------------------------- source tags


def tags(text: str) -> list[tuple[str, str]]:
    """Every ``[source: …]``, ``[label: …]`` and ``[sealed-from: …]`` tag in a piece of text: ``(name, value)``, in order.

    >>> tags("- Heron ships in October [label: amber] [Sealed-From: bram] [source: operator 2026-09-15]")
    [('label', 'amber'), ('sealed-from', 'bram'), ('source', 'operator 2026-09-15')]
    """
    return [
        (match.group("name").lower(), match.group("value").strip())
        for match in _TAG_RE.finditer(text)
    ]


def source_refs(line: str) -> list[str]:
    """Every ``[source: …]`` reference in a piece of text, stripped.

    >>> source_refs("- Short replies. [source: log/2026-09.md#e03] [source: operator]")
    ['log/2026-09.md#e03', 'operator']
    """
    return [value for name, value in tags(line) if name == "source"]


def fact_tags(text: str) -> dict[str, Any]:
    """The label and seals one fact carries, and what is wrong with how they are written.

    ``{"label": str | None, "sealed_from": [ids], "problems": [messages]}``. The label is
    returned lowercased and unchecked: which labels exist is :mod:`acquaint.trust`'s
    business. A tag that starts like ``[label`` or ``[sealed from`` but is not written
    ``[label: <label>]`` or ``[sealed-from: <id>, <id>]`` is a problem, never ignored.

    >>> fact_tags("- Cy is changing jobs. [label: red] [sealed-from: bram, person:dee] [source: operator]")
    {'label': 'red', 'sealed_from': ['bram', 'person:dee'], 'problems': []}
    >>> for problem in fact_tags("- Heron slips. [label amber] [sealed_from: bram] [source: operator]")["problems"]:
    ...     print(problem)
    '[label amber]' is not a tag acquaint reads; write [label: <label>]
    '[sealed_from: bram]' is not a tag acquaint reads; write [sealed-from: <id>, <id>]
    """
    label, sealed_from, problems = None, [], []
    for match in _FACT_TAG_LIKE_RE.finditer(text):
        written = match.group(0)
        is_label = match.group("name").lower() == "label"
        strict = _TAG_RE.fullmatch(written)
        if not strict:
            hint = "[label: <label>]" if is_label else "[sealed-from: <id>, <id>]"
            problems.append(f"{written!r} is not a tag acquaint reads; write {hint}")
            continue
        value = strict.group("value").strip().lower()
        if is_label:
            if label is not None:
                problems.append(f"{written!r} is a second label; a fact has one")
            elif not _TAG_LABEL_RE.fullmatch(value):
                problems.append(f"{written!r} does not name one label")
            else:
                label = value
            continue
        ids = [part.strip() for part in value.split(",")]
        if all(_TAG_ID_RE.fullmatch(part) for part in ids):
            sealed_from += ids
        else:
            problems.append(
                f"{written!r} lists ids separated by commas, e.g. [sealed-from: ada-lovelace, person:bram]"
            )
    return {"label": label, "sealed_from": sealed_from, "problems": problems}


def map_seals(text: str, change: Callable[[str], str]) -> str:
    """A Markdown text with ``change`` applied to every id it is sealed from: in its frontmatter's ``sealed_from`` and in its ``[sealed-from: …]`` tags. The rest stays as it was typed, comments included. A frontmatter that would then say anything else than the same with those ids changed (an id that is an anchor, or comes from a merge) is left as it was.

    >>> map_seals("---\\nsealed_from: [ada, bram]  # for now\\n---\\n- Late. [sealed-from: ada]\\n", lambda ref: "eve" if ref == "ada" else ref)
    '---\\nsealed_from: [eve, bram]  # for now\\n---\\n- Late. [sealed-from: eve]\\n'
    """

    def each(ids: str) -> str:
        return re.sub(r"[^\s,@](?:[^,]*[^\s,])?", lambda found: change(found[0]), ids)

    def in_tag(found: re.Match) -> str:
        if found["name"].lower() != "sealed-from":
            return found[0]
        start, end = (at - found.start() for at in found.span("value"))
        return found[0][:start] + each(found["value"]) + found[0][end:]

    text = _TAG_RE.sub(in_tag, normalize_newlines(text))
    header = _FRONTMATTER_RE.match(text)
    try:
        root = yaml.compose(header["yaml"], Loader=_Loader) if header else None
    except yaml.YAMLError:
        return text  # what is in it cannot be told
    written = {}
    for key, node in _pairs(root) if isinstance(root, yaml.MappingNode) else ():
        for item in node.value if isinstance(node, yaml.SequenceNode) else [node]:
            if key == "sealed_from" and isinstance(item, yaml.ScalarNode):
                is_quoted = item.style in ("'", '"')
                written[item.start_mark.index, item.end_mark.index] = (
                    item.value,
                    is_quoted,
                )
    before, errors = load_yaml(header["yaml"]) if written else (None, None)
    if errors or not isinstance(before, dict):
        return text
    at, original = header.start("yaml"), text
    for (start, end), (ids, is_quoted) in sorted(written.items(), reverse=True):
        if (new := each(ids)) != ids:
            was = text[at + start : at + end]
            # one id that became several is still one item of a [list]
            is_plain = load_yaml(new)[0] == new and new.count(",") == ids.count(",")
            is_plain = is_plain and not is_quoted  # a comma in quotes is no new item
            typed = new if is_plain else json.dumps(new)
            line_end = "\n" if was.endswith("\n") else ""  # of a block of text
            text = text[: at + start] + typed + line_end + text[at + end :]

    def changed(seal: Any) -> Any:
        if isinstance(seal, list):
            return [changed(item) for item in seal]
        is_id = seal is not None and not isinstance(seal, (dict, set))
        return each(str(seal)) if is_id and each(str(seal)) != str(seal) else seal

    now = _FRONTMATTER_RE.match(text)
    expected = {**before, "sealed_from": changed(before["sealed_from"])}
    return text if now and load_yaml(now["yaml"]) == (expected, []) else original


def disclosed_refs(value: Any) -> list[str]:
    """The record references a log entry's ``disclosed:`` field lists, lowercased: ``project:heron, org:example`` or ``[project:heron]``.

    >>> disclosed_refs("[project:heron, Org:Example-Client]"), disclosed_refs(""), disclosed_refs(["project:heron"])
    (['project:heron', 'org:example-client'], [], ['project:heron'])
    """
    if isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        parts = str(value or "").strip().strip("[]").split(",")
    return [p.strip().strip("'\"").lower() for p in parts if p.strip().strip("'\"")]


def source_kind(ref: str) -> str:
    """Classify one source reference.

    One of ``url``, ``file``, ``self``, ``operator``, ``none-located``, ``other``
    (free text: accepted, not checkable), or a defect: ``self-unquoted``,
    ``placeholder``, ``date-only``, ``empty``.

    >>> [source_kind(r) for r in ["https://example.org/x", "log/2026-09.md#e01", "self: 'don't email me'",
    ...     "self, it's what they're like", 'self: " "', "operator", "none located", "2026-09-01T10:00Z",
    ...     "last Tuesday", "todo: find link", "", "email to Ada on 2026-09-01"]]
    ['url', 'file', 'self', 'self-unquoted', 'self-unquoted', 'operator', 'none-located', 'date-only', 'date-only', 'placeholder', 'empty', 'other']
    """
    ref = " ".join(ref.split())
    lowered = ref.lower()
    if not ref:
        return "empty"
    if re.match(r"https?://\S+", ref):
        return "url"
    if lowered.startswith(NONE_LOCATED):
        return "none-located"
    if _PLACEHOLDER_RE.match(lowered):
        return "placeholder"
    if not _DATE_NOISE_RE.sub("", _TIMESTAMP_RE.sub("", ref)).strip():
        return "date-only"
    if re.match(r"self\b", lowered):
        return "self" if _QUOTE_RE.search(ref) else "self-unquoted"
    if re.match(r"operator\b", lowered):
        return "operator"
    if re.match(r"[\w./-]+\.(md|yaml|yml|txt)(#\S+)?$", ref):
        return "file"
    return "other"


_VALID_SOURCES = {"url", "file", "self", "operator", "none-located", "other"}


def source_problem(text: str) -> str | None:
    """Why a preference-bearing item is not sourced, or ``None`` when it is.

    A source is a permalink, a file anchor (``log/2026-09.md#e03``), the person's own
    words (``self: "…"``), the operator's statement (``operator``), or an explicit
    ``none located``. A date alone is not a source, and neither is a placeholder.

    >>> source_problem("- Prefers calls.")
    'no [source: …] tag'
    >>> source_problem('- Prefers calls. [source: self: "call me, never email"]') is None
    True
    >>> source_problem("- Prefers calls. [source: self, 2026-09-01]")
    'self-stated sources need the quoted words: [source: self: "…"]'
    >>> source_problem("- Prefers calls. [source: TODO]")
    "'TODO' is a placeholder, not a source: write none located if you looked and found nothing; an inference goes under Hypotheses with its evidence"
    """
    refs = source_refs(text)
    if not refs:
        return "no [source: …] tag"
    kinds = [source_kind(ref) for ref in refs]
    if any(kind in _VALID_SOURCES for kind in kinds):
        return None
    if "placeholder" in kinds:
        return (
            f"{refs[kinds.index('placeholder')]!r} is a placeholder, not a source: write none located "
            "if you looked and found nothing; an inference goes under Hypotheses with its evidence"
        )
    if "self-unquoted" in kinds:
        return 'self-stated sources need the quoted words: [source: self: "…"]'
    if "date-only" in kinds:
        return "a date alone is not a source"
    return "empty [source: ] tag"


# ------------------------------------------------------------------------------ log

#: How the ``via`` field of a log entry starts when an outside program wrote it (:mod:`acquaint.callers`).
CALLER_VIA = "caller:"
_REVIEWED_RE = re.compile(r"(?P<log>log/\d{4}-\d{2}\.md)(?:#e?(?P<entry>\d+))?")


def from_caller(entry: dict) -> str | None:
    """The outside caller that wrote a log entry, or ``None``: nobody has checked what such an entry says.

    >>> from_caller({"text": "likes tea", "via": "caller:helper"}), from_caller({"text": "likes tea"})
    ('helper', None)
    """
    via = str(entry.get("via", ""))
    return via.removeprefix(CALLER_VIA).strip() if via.startswith(CALLER_VIA) else None


def reviewed_through(meta: dict) -> tuple[str, int]:
    """The last log entry the operator went through (``consolidated_through: log/2026-09.md#e07`` in the entry file), to compare with :func:`log_place`. Anything written otherwise says nothing was.

    >>> reviewed_through({"consolidated_through": "log/2026-09.md#e07"}), reviewed_through({"consolidated_through": "zzz"})
    (('log/2026-09.md', 7), ('', 0))
    """
    match = _REVIEWED_RE.fullmatch(str(meta.get("consolidated_through") or "").strip())
    return (match["log"], int(match["entry"] or 0)) if match else ("", 0)


def log_place(name: str, entry_id: str) -> tuple[str, int]:
    """Where an entry stands in time: its log file, then its number."""
    return name, int(re.sub(r"\D", "", entry_id) or 0)


def parse_log(text: str) -> list[dict]:
    """Entries of an append-only ``log/YYYY-MM.md`` file, oldest first.

    Headings may use ``·``, ``-`` or ``|`` between their parts; an escaped prose line
    (a leading backslash, see :func:`format_log_entry`) is unescaped.

    >>> entry = format_log_entry("e01", "2026-09-11", "observation", "- kind: rule, they said",
    ...                          source="https://example.org/thread/1")
    >>> parse_log(entry)
    [{'id': 'e01', 'date': '2026-09-11', 'kind': 'observation', 'text': '- kind: rule, they said', 'source': 'https://example.org/thread/1'}]
    """
    text = normalize_newlines(text)
    found = list(_LOG_HEADING_RE.finditer(text))
    entries = []
    for match, following in zip(found, found[1:] + [None]):
        end = following.start() if following else len(text)
        entry = {key: match.group(key) for key in ("id", "date", "kind")}
        prose, fields = [], {}
        for line in text[match.end() : end].strip("\n").split("\n"):
            field = _LOG_FIELD_RE.match(line)
            if field:
                fields[field.group("key")] = field.group("value").strip()
            elif line.strip():
                prose.append((line[1:] if line.startswith("\\") else line).rstrip())
        entries.append({**entry, "text": "\n".join(prose), **fields})
    return entries


def next_log_id(text: str) -> str:
    """The next free entry id in a log, counting every ``## eNN`` heading however it is written.

    >>> next_log_id("## e01 · 2026-09-01 · observation\\nx\\n## e07 - 2026-09-02 - note\\ny\\n")
    'e08'
    >>> next_log_id("")
    'e01'
    """
    numbers = [int(n) for n in _LOG_ID_RE.findall(normalize_newlines(text))]
    return f"e{max(numbers, default=0) + 1:02d}"


def format_log_entry(
    entry_id: str,
    date: str,
    kind: str,
    text: str,
    *,
    source: str | None = None,
    **fields: str,
) -> str:
    """One log entry: a ``## id · date · kind`` heading, the observation on one line, then ``- key: value`` fields.

    An observation that would read as a field, a heading or a list item is escaped with a
    leading backslash, so captured text can never forge an entry or change its kind.
    """
    line = " ".join(text.split())
    if _NEEDS_ESCAPE_RE.match(line):
        line = "\\" + line
    lines = [f"## {entry_id} · {date} · {kind}", line]
    if source is not None:
        lines.append(f"- source: {' '.join(source.split())}")
    lines += [
        f"- {key}: {' '.join(str(value).split())}"
        for key, value in fields.items()
        if value
    ]
    return "\n".join(lines) + "\n"
