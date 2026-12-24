"""Names in a prompt, resolved before an agent answers it: the ``acquaint-prompt-names`` hook.

A question such as "can Bram open the page?" does not read as being about people, so an
agent may look for an account called Bram and find none, when the record has said all
along that Bram is what someone else is called. This command, run by an agent host each
time a prompt is sent (Claude Code's ``UserPromptSubmit``), prints one line per person the
prompt names::

    acquaint: "Bram" is person:abraham-example (Abraham Example)

and nothing at all when it names nobody. It is off until ``config.toml`` says so::

    [prompt_names]
    enabled = true
    ignore = ["rose"]     # words that are not meant as a name here

It reads each person's names in one pass and keeps no copy of them, so a record that is
forgotten is forgotten here too. It never fails a prompt: a store or a record that cannot
be read is left out, silently, since what a hook prints is read as context.

>>> from acquaint.store import Store
>>> store = Store(files={"people/abraham-example/PROFILE.md":
...     "---\\nname: Abraham Example\\naka: [Bram]\\n---\\n"})
>>> lines_for("Can Bram open the page?", names_in(store.files))
['acquaint: "Bram" is person:abraham-example (Abraham Example)']
>>> lines_for("Can we open the page?", names_in(store.files))
[]
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from acquaint.lookup import normalize
from acquaint.records import normalize_newlines, slugify
from acquaint.store import (
    _SEGMENT_RE,
    CALLER_ENVVAR,
    ENTRY_FILE,
    KIND_DIRS,
    config_path,
    data_dir,
)

__all__ = ["Named", "entry_files", "lines_for", "main", "names_in", "settings"]

#: How much of a prompt is read: what is pasted under the question names many people, and
#: the question is not about them.
MAX_PROMPT = 4000

#: How much of an entry file is read, in bytes: its frontmatter comes first.
MAX_ENTRY = 64_000

#: How many people one prompt is told about: more than that is a pasted text.
MAX_LINES = 5

#: The longest run of words looked up as one name.
MAX_WORDS = 4

#: The shortest name looked up: two letters are more often a word, or initials.
MIN_LETTERS = 3

#: Ordinary words that are also given names. Alone, one counts only when it is written
#: with a capital that does not merely start a sentence, whoever it is recorded for.
ORDINARY = frozenset(
    "ace amber angel april art august autumn bay bill bishop brook buck cash chance "
    "chase christian clay cliff cole crystal daisy dale dawn dean dollar drew earnest "
    "eve faith flora ford frank gene gin glen grace grant guy hale harmony hazel heath "
    "heather hope hunter iris ivy jack jade jasmine jean jewel joy june king lance "
    "lane lily mark mason max may melody mercy miles misty nick olive opal pat patience "
    "pearl penny piper pierce poppy ray reed rich rob robin rose ruby rusty sage sandy "
    "sky sterling stone storm sue summer sunny tiffany trinity van victor violet wade "
    "ward warren will willow winter wren "
    "abe art barb basil ben bob buddy can carol chip christmas chuck dev dick dot duke earl "
    "ernst fay forest forrest gale gay herb jay ken kit laurel lee len link major marina "
    "marine min myrtle norm nova patsy peg pierre pierrot precious ram ray rocky rod rosa "
    "rosetta scout skip sonny star stella tab tad teddy tim val viola wolf zip "
    "aimee blanche claire constant desire fleur franc juste marin noel olive parfait "
    "reine rose christ ehre engel heide hell licht linde mai sonne wilde".split()
)

#: What stands before a name and is no part of it.
TITLES = frozenset(
    "dr mr mrs ms miss mx prof professor sir dame rev st herr frau mme mlle madame "
    "monsieur maitre don dona".split()
)

#: The titles that are also first names: one only when two more words follow.
NAMES_TOO = frozenset("dame dona don".split())

#: The small words inside a name, which are written without a capital.
PARTICLES = frozenset(
    "the of and van von der den dem de du des del della di da das do dos la le les el al "
    "bin bint ibn abu ben ter ten zu zum zur y e af av".split()
)

#: Words with a capital that follow a name and are no surname: "call Anna Friday".
DAYS = frozenset(
    "monday tuesday wednesday thursday friday saturday sunday montag dienstag mittwoch "
    "donnerstag freitag samstag sonntag january february march april june july august "
    "september october november december januar februar marz mai juni juli oktober "
    "dezember".split()
)

#: What says that a name is meant for somebody else than the one just named.
OTHERS = frozenset("other another autre andere anderen anderer".split())

#: The words of :data:`OTHERS` that say nothing of who follows: "tell one another Ada is here".
EACH_OTHER = frozenset({("each", "other"), ("one", "another")})

#: The most words of a name that is printed: more than that is a sentence.
MAX_NAME_WORDS = 5

_WORD = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*")
_POSSESSIVE = re.compile(r"['\u2019]s\Z")
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
#: What may stand between the start of a sentence and its first word.
_OPENERS = " \t\r\"'([\u201c\u2018\u201e\u00ab*>#\u2022\u2013\u2014-"
#: What a sentence, a cell or a clause ends with.
_ENDS = ".!?:|\n\u2026"
#: A line before its first word: marks, a check box, the number or letter of an item.
_NOTHING_YET = re.compile(r"[\W_]*(?:\[[xX]\][\W_]*)?(?:(?:\d{1,3}[.)]|[a-z]\))[\W_]*)?")
#: The word French runs into the next one: "d'Anna", "qu'Anna".
_ELIDED = re.compile(r"(?:[cdjlmnst]|qu)['\u2019](?=[^\W\d_])", re.I)
#: One part of a surname, which may have a capital inside, after a prefix: "LeBlanc",
#: "DeLaCruz". A prefix is one only before a capital: with two ways to read "Data", a long
#: compound would take for ever.
_SURNAME_PART = (
    r"(?:(?:Mc|Mac|Fitz|St|Le|La|De|Del|Della|Den|Der|Des|Di|Da|Dos|Du|Van|Von)"
    r"(?=[A-Z])){0,2}"
    r"(?!\d)\w[^\W\d_A-Z]+"
)
#: What looks like a surname: "Weber", "Weber-Smith", "O'Brien", "McDonald", "DeVries"; not
#: "OK", "PR" or "GitHub".
_SURNAME = re.compile(
    rf"(?:[A-Z]['\u2019])?{_SURNAME_PART}"
    rf"(?:['\u2019-](?:[A-Z]['\u2019])?{_SURNAME_PART})*"
)
#: What joins a first name to such a surname.
_JOINED = re.compile(
    r"[ \t]+(?:(?:van|von|de|del|della|di|da|du|dos|bin|bint|ibn|ter|ten)[ \t]+)"
    r"(?:(?:der|den|dem|la|las|los|l)[ \t]+)?(?=[^\W\d_a-z])"
)
#: The two entries of a frontmatter that are read. The rest of a record (every handle,
#: every link) would take most of the time. An entry ends before the next key, and before a
#: line that starts with what no YAML value may start with.
_NAMES_ONLY = re.compile(
    r"^(?:name|aka)[ \t]*:.*(?:\n(?![\w\"'?{][^\n]*:|[@`%]).*)*", re.M
)
#: How many of these entries are read, and how many lines are left out of them in all, to
#: find what can be read of a broken record: it is not worth more time.
MAX_ENTRIES = 20
MAX_LEFT_OUT = 10
#: The longest entry that is tried without its last lines: each try reads all of it again.
MAX_TRIED = 4000
#: The longest id that is printed.
MAX_SLUG = 80
#: Code is not about people. (A fence that is not closed ends with the prompt.)
_CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`", re.S)
#: The hyphens that are not the one of the keyboard.
_HYPHENS = str.maketrans("\u2010\u2011", "--")
_QUOTES = "\"'\u201c\u201d\u201e\u2018\u2019\u00ab\u00bb"
#: What a note about somebody is written in, after their name.
_NOTE = re.compile(r"\(.*?(?:\)|\Z)|\[.*?(?:\]|\Z)")
#: A name that is printed: letters of any script, digits, and what names are joined with.
_PLAIN_NAME = re.compile(r"[^\W_][\w .,'\u2019-]*")
#: PyYAML's C parser reads the same YAML ten times faster, where it was built.
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@dataclass(frozen=True)
class Named:
    """A person's id, the name they go by, and what they are called: ``forms``, which
    count as they are written, ``first``, the first word of the name, which needs a capital
    when it stands alone, and ``parts``, its later words, whose capital must not be the one
    that starts a sentence."""

    slug: str
    name: str
    forms: tuple[str, ...]
    first: tuple[str, ...] = ()
    parts: tuple[str, ...] = ()


def names_in(files: Mapping[str, str]) -> Iterator[Named]:
    """Every person's names, from the store's ``files``: the id, the name and its parts,
    and the ``aka`` of the entry file. Handles are left out: they are not what a prompt
    calls somebody, and many are ordinary words."""
    folder = KIND_DIRS["person"]
    for path in files:
        parts = path.split("/")
        if len(parts) != 3 or parts[0] != folder or parts[2] != ENTRY_FILE:
            continue
        if not _SEGMENT_RE.fullmatch(parts[1]) or len(parts[1]) > MAX_SLUG:
            continue  # no id of the store's, and it would be printed
        try:
            named = _named(parts[1], _frontmatter(files[path]))
        except Exception:  # noqa: BLE001 -- one record is never worth a prompt; lint reports it
            continue
        yield named


def _named(slug: str, meta: Mapping[str, Any]) -> Named:
    """What a record's frontmatter says its person is called.

    >>> _named("a-l", {"name": 'Dr. Ada "Countess" B. Lovelace', "aka": ["Ada", "Bram"]})
    ... # doctest: +NORMALIZE_WHITESPACE
    Named(slug='a-l', name='', forms=('a-l', 'Dr. Ada "Countess" B. Lovelace',
        'Ada Countess B. Lovelace', 'Ada Lovelace', 'Countess', 'Bram'),
        first=('Ada',), parts=('Lovelace',))
    """
    said = _line(meta.get("name"))
    name = said or slug
    aka = meta.get("aka") or ()
    aka = [_line(a) for a in (aka if isinstance(aka, (list, tuple)) else [aka])]
    written = _NOTE.sub(" ", name).split()
    while len(written) > 1 and (title := normalize(written[0])) in TITLES:
        if title in NAMES_TOO and len(written) < 3:
            break
        del written[0]
    words = [word.strip(_QUOTES + ",") for word in written]
    nicknames = [
        bare for bare, word in zip(words, written) if word[0] in _QUOTES and bare
    ]
    usual = [w for w in words if len(normalize(w)) > 1 and w not in nicknames]
    # `acquaint new` puts every word of a name in the aka, and `rename` leaves those of the
    # old name there, beside the old id: they are not what somebody is called beside it. A
    # first name written in small letters, unlike the name's, is.
    own = {normalize(word) for word in name.split()}
    starts = _id_starts(a for a in aka if a.islower() and "-" in a)
    old = [a.split() for a in aka if len(a.split()) > 1 and _is_former(a, starts)]
    first = {normalize(former[0]) for former in old}
    later = {normalize(word) for former in old for word in former[1:]}
    called, once_first, once_later = [], [], []
    for a in aka:
        if normalize(a) in own:
            if (
                a.islower()
                and a not in name.split()
                and [_key(a)] == [_key(w) for w in usual[:1]]
            ):
                called.append(a)
        elif normalize(a) in first or normalize(a) in later:
            (once_first if normalize(a) in first else once_later).append(a)
        else:
            called.append(a)
    if not said:  # nothing tells which of these words are only a part of the name
        once_later += [a for a in called if len(a.split()) == 1]
        called = [a for a in called if len(a.split()) > 1]
    alone = {normalize(word) for word in usual}
    forms = [slug, name, " ".join(words), " ".join(usual), *nicknames]
    if len(usual) > 2:
        forms.append(f"{usual[0]} {usual[-1]}")
    forms = [f for f in forms if normalize(f) not in alone] + called
    parts = [w for w in usual[1:] + once_later if normalize(w) not in PARTICLES]
    return Named(
        slug,
        name if _is_plain(name) else "",
        tuple(dict.fromkeys(forms)),
        tuple(usual[:1] + once_first),
        tuple(parts),
    )


def _id_starts(ids: Iterable[str]) -> set[str]:
    """What each of the ``ids`` starts with, word by word.

    >>> sorted(_id_starts(["anna-page--acme"]))
    ['anna', 'anna-page', 'anna-page-', 'anna-page--acme']
    """
    return {
        "-".join(words[:n])
        for words in (id_.split("-") for id_ in ids)
        for n in range(1, len(words) + 1)
    }


def _is_former(name: str, starts: Collection[str]) -> bool:
    """Whether an old id was made from ``name``: it is its words, or starts with them (a
    qualifier or a number may follow). ``starts`` is what the ids start with.

    >>> starts = _id_starts(["anna-page--acme"])
    >>> _is_former("Anna Page", starts), _is_former("Anna P", starts)
    (True, False)
    """
    try:
        slug = slugify(name)
    except ValueError:  # no letter an id is made of
        return False
    return "-" in slug and slug in starts  # one word of several says too little


def _is_plain(name: str) -> bool:
    """Whether a name is only a name, so that it can be printed into a prompt."""
    words = name.split()
    return (
        bool(_PLAIN_NAME.fullmatch(name))
        and len(words) <= MAX_NAME_WORDS
        and not any(w.endswith(".") and len(w) > 5 for w in words)  # a sentence's
        and all(not w[0].islower() or normalize(w) in PARTICLES for w in words)
    )


def entry_files(root: Path) -> dict[str, str]:
    """The people's entry files under a data root, by their path in the store. Read
    directly: opening the store takes longer than all of this, and a prompt waits."""
    folder = KIND_DIRS["person"]
    found = {}
    for person in sorted((root / folder).iterdir()):
        entry = person / ENTRY_FILE
        try:
            if person.is_symlink() or entry.is_symlink() or not entry.is_file():
                continue
            with entry.open("rb") as stream:
                text = stream.read(MAX_ENTRY).decode("utf-8", "replace")
        except OSError:  # it may not be read, or was removed since it was listed
            continue
        found[f"{folder}/{person.name}/{ENTRY_FILE}"] = text
    return found


def _frontmatter(text: str) -> dict:
    """The ``name`` and the ``aka`` of an entry file."""
    found = _FRONTMATTER.match(normalize_newlines(text))
    if not found:
        return {}
    entries = _NAMES_ONLY.findall(found.group(1))[:MAX_ENTRIES]
    meta = _mapping("\n".join(entries))
    if not meta.get("name"):  # written in some other way, or not at all
        meta = _mapping(found.group(1))
    if not meta:  # what is wrong with one line is no reason to lose the others
        left_out = 0
        for entry in entries:
            lines = entry.split("\n")
            # a line that is no YAML was taken for a part of the entry above it
            while not (read := _mapping("\n".join(lines))) and len(lines) > 1:
                if len(entry) > MAX_TRIED or (left_out := left_out + 1) > MAX_LEFT_OUT:
                    break
                del lines[-1]
            meta |= read
    return meta


def _mapping(text: str) -> dict:
    """The mapping ``text`` holds as YAML; an empty one when it cannot be read."""
    with contextlib.suppress(yaml.YAMLError, ValueError):  # a date such as 2026-02-31
        read = yaml.load(text, Loader=_LOADER)  # a SafeLoader
        if isinstance(read, dict):
            return read
    return {}


def _line(value: Any) -> str:
    """``value`` on one line, of the characters that print; ``""`` for what is no word (a
    list may hold itself many times over)."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    text = unicodedata.normalize("NFC", " ".join(str(value).split()))
    return "".join(c for c in text if c.isprintable())[:80]


def lines_for(
    prompt: str, people: Iterator[Named], *, ignore: Collection[str] = ()
) -> list[str]:
    """One line for each name of the prompt that is somebody's, in the order they come.

    The longest run of words wins ("Ada Lovelace" is one name, not two), and a name that
    several people have is given with all of them, to be asked about, never picked.
    """
    owners: dict[tuple[str, ...], dict[str, Named]] = {}
    needs: dict[tuple[str, ...], int] = {}  # which capital a name needs: the least asked
    slugs = set()
    for person in people:
        slugs.add(person.slug)
        for forms, capital in ((person.forms, 0), (person.first, 1), (person.parts, 2)):
            for key in map(_key, forms):
                if len("".join(key)) >= MIN_LETTERS:
                    owners.setdefault(key, {})[person.slug] = person
                    needs[key] = min(capital, needs.get(key, 2))
    for word in ignore:
        owners.pop(_key(word), None)
    said: dict[tuple[str, ...], str] = {}  # what was written, by whose name it is
    own: dict[tuple[str, ...], set[str]] = {}  # the words of whoever has a name
    sure = set()  # who was named by a name nobody else has
    others = set()  # whose name is said to be somebody else's: "the other Ada"
    known = {}
    prompt = unicodedata.normalize("NFC", prompt[:MAX_PROMPT]).translate(_HYPHENS)
    for written, key, capital, beside, other in _runs(_CODE.sub(" ` ", prompt), owners):
        needed = needs[key]
        if written not in slugs:
            # "will" is a word and so is "will sample"; "Jean-Luc" is none
            if key[0] in ORDINARY and (" " in written or ORDINARY.issuperset(key)):
                needed = 2
            # "Anna Weber" is not the Anna Page one knows, whose own words may follow
            rest = {*_key(" ".join(beside if needs[key] == 2 else beside[1:]))}
            if rest and key not in own:
                own[key] = {
                    word
                    for person in owners[key].values()
                    for form in person.forms + person.first + person.parts
                    for word in _key(form)
                }
            if rest and not rest & own[key]:
                continue
        if capital < needed:
            continue
        who = tuple(owners[key])
        if other and len(who) == len(key) == 1:
            continue  # not the one who is known
        known |= owners[key]
        if len(who) == 1:
            sure.add(who[0])
        if other:
            others.add(who)
        said.setdefault(who, written)
    lines = []
    for who, written in said.items():
        if len(who) > 1 and who in others:  # none of those who were named in full
            left = [slug for slug in who if slug not in sure]
        else:
            left = who if len(who) == 1 or not sure & {*who} else ()
        refs = [
            f"person:{slug} ({known[slug].name})"
            if known[slug].name
            else f"person:{slug}"
            for slug in left[:MAX_LINES]
        ]
        if len(left) > MAX_LINES:
            refs.append(f"{len(left) - MAX_LINES} more")
        if len(who) == 1:
            lines.append(f'acquaint: "{written}" is {refs[0]}')
        elif refs:
            lines.append(f'acquaint: "{written}" may be {" or ".join(refs)}: ask which')
    return lines if len(lines) <= MAX_LINES else []


def _key(form: str) -> tuple[str, ...]:
    """A name as it is compared: word by word, so "is a" is not "Isa"; ``()`` when a word
    of it holds no letter that can be compared.

    >>> _key("Ada-Lovelace") == _key("ada lovelace"), _key("is a") == _key("Isa")
    (True, False)
    """
    words = [normalize(w) for w in re.split(r"[\s.-]+", _POSSESSIVE.sub("", form)) if w]
    return tuple(words) if all(words) else ()


def _runs(
    prompt: str, known: Collection[tuple[str, ...]]
) -> Iterator[tuple[str, tuple[str, ...], int, tuple[str, str], bool]]:
    """The runs of words of the prompt that are in ``known``: as written, as compared,
    their capital (0 for none, 1 for the one a sentence starts with, 2 for one that says it
    is a name), for a run of one word the words before and after it that look like the rest
    of a longer name, and whether it follows one of :data:`OTHERS`. A run is words with spaces between them (or the full
    stop of a title or an initial), and no part of a path, an address or a handle."""
    words = list(_WORD.finditer(prompt))
    longest = [1] * len(words)  # how many words from here on may be one name
    for at in range(len(words) - 2, -1, -1):
        between = prompt[words[at].end() : words[at + 1].start()]
        if _is_short(words[at].group()):
            between = between.removeprefix(".")
        if not between.strip(" \t"):
            longest[at] = min(MAX_WORDS, longest[at + 1] + 1)

    def surname(at: int) -> str:  # the word there, when it looks like a part of a name
        word = _POSSESSIVE.sub("", words[at].group())
        looks = word[0].isupper() and _SURNAME.fullmatch(word)
        return word if looks and normalize(word) not in TITLES | DAYS else ""

    def after(at: int) -> str:  # "Weber" of "Anna Weber", "Vries" of "Anna de Vries"
        joined = _JOINED.match(prompt, words[at].end())
        if joined:
            return surname(
                next(n for n in range(at, len(words)) if words[n].start() >= joined.end())
            )
        return surname(at + 1) if longest[at] > 1 else ""

    def read(at: int, count: int):
        run = words[at : at + count]
        elided = _ELIDED.match(run[0].group())
        for start in (run[0].start(), elided and run[0].start() + elided.end()):
            if start is None:
                continue
            written = _POSSESSIVE.sub("", prompt[start : run[-1].end()])
            key = _key(written)
            if key not in known:  # "Ada B. Lovelace" is Ada Lovelace
                middle = (word for word in key[1:-1] if len(word) > 1)
                key = (*key[:1], *middle, *key[-1:])
            if key not in known or not _stands_alone(prompt, start, run[-1].end()):
                continue
            first = prompt[start].isupper() * (1 if _starts(prompt, run[0]) else 2)
            previous = words[at - 1].group() if at and longest[at - 1] > 1 else ""
            said = normalize(_ELIDED.sub("", previous))
            other = said in OTHERS and not (
                at > 1
                and longest[at - 2] > 1  # with no comma between them
                and (normalize(words[at - 2].group()), said) in EACH_OTHER
            )
            if count > 1:
                capital = 2 if any(w.group()[0].isupper() for w in run[1:]) else first
                return written, key, capital, ("", ""), other
            before = ""
            if previous and not _starts(prompt, words[at - 1]):
                word = previous  # any capital: "the GitHub Page" is nobody
                if len(word) > 1 and word[0].isupper() and normalize(word) not in TITLES:
                    before = word
            owns = _POSSESSIVE.search(run[0].group())
            return written, key, first, (before, "" if owns else after(at)), other
        return None

    at = 0
    while at < len(words):
        for count in range(longest[at], 0, -1):
            found = read(at, count)
            if found:
                yield found
                at += count - 1
                break
        at += 1


def _is_short(word: str) -> bool:
    """Whether a full stop after ``word`` belongs to it: a title, or an initial."""
    return len(word) == 1 and word.isupper() or normalize(word) in TITLES


def _stands_alone(prompt: str, start: int, end: int) -> bool:
    """Whether ``prompt[start:end]`` is no part of a path, an address, a handle or a call."""
    return not (
        re.search(r"[\w/@.\\#$<-]\Z", prompt[max(0, start - 1) : start])
        or re.match(r"[/@\\_=(]|\.\w", prompt[end : end + 2])
    )


def _starts(prompt: str, word: re.Match) -> bool:
    """Whether ``word`` is the first of a sentence, a line, a table's cell or a list item."""
    line = prompt[max(0, word.start() - 60) : word.start()].rpartition("\n")
    if (line[1] or word.start() <= 60) and _NOTHING_YET.fullmatch(line[2]):
        return True
    at = word.start()
    while at and prompt[at - 1] in _OPENERS:
        at -= 1
    if prompt[max(0, at - 1) : at] == ")" and prompt[max(0, at - 2) : at - 1] in _ENDS:
        return True  # "(see above.) Then"
    if prompt[max(0, at - 1) : at] != ".":
        return prompt[max(0, at - 1) : at] in _ENDS
    last = re.search(r"[^\W_]+(?=\.\Z)", prompt[max(0, at - 12) : at])
    return not (last and _is_short(last.group()))


def settings(text: str | None = None) -> dict[str, Any]:
    """``[prompt_names]`` of ``config.toml``: ``{enabled, ignore}``, off unless it says
    ``enabled = true`` and nothing about it is wrong.

    >>> settings('[prompt_names]\\nenabled = true\\nignore = ["rose"]')
    {'enabled': True, 'ignore': ['rose']}
    >>> settings("")["enabled"], settings("[prompt_names]\\nenabled = 1")["enabled"]
    (False, False)
    """
    import tomllib

    if text is None:
        path = config_path()
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
    found = tomllib.loads(text).get("prompt_names")
    found = found if isinstance(found, dict) else {}
    ignore = found.get("ignore")
    ignore = ignore if isinstance(ignore, list) else []
    return {
        "enabled": found.get("enabled") is True,
        "ignore": [word for word in ignore if isinstance(word, str)],
    }


def main() -> None:
    """The hook: reads the host's JSON (``{"prompt": …}``) on stdin, prints what
    :func:`lines_for` finds, and always ends with 0."""
    try:
        said = settings()
        # it names people from the whole store, so a caller that may see only some gets nothing
        if said["enabled"] and CALLER_ENVVAR not in os.environ:
            prompt = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
            prompt = prompt.get("prompt") if isinstance(prompt, dict) else None
            if isinstance(prompt, str) and prompt.strip():
                people = names_in(entry_files(data_dir()))
                lines = lines_for(prompt, people, ignore=said["ignore"])
                if lines:
                    text = "\n".join(lines) + "\n"
                    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
                    sys.stdout.buffer.flush()  # here, where a closed pipe is caught
    except Exception:  # noqa: BLE001 -- a prompt is never held up, or filled, by this
        with contextlib.suppress(Exception):  # nor by what Python still writes as it ends
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)


if __name__ == "__main__":
    main()
