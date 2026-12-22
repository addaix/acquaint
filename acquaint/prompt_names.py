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
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from acquaint.lookup import normalize
from acquaint.records import normalize_newlines
from acquaint.store import _SEGMENT_RE, ENTRY_FILE, KIND_DIRS, config_path, data_dir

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

#: The small words inside a name, which are written without a capital.
PARTICLES = frozenset(
    "the of and van von der den dem de du des del della di da das do dos la le les el al "
    "bin bint ibn abu ben ter ten zu zum zur y e af av".split()
)

#: The most words of a name that is printed: more than that is a sentence.
MAX_NAME_WORDS = 5

_WORD = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*")
_POSSESSIVE = re.compile(r"['\u2019]s\Z")
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
#: What may stand between the start of a sentence and its first word.
_OPENERS = " \t\r\"'([\u201c\u2018\u201e\u00ab*>#\u2022\u2013\u2014-"
#: The number of a list's item, before its first word.
_NUMBERED = re.compile(r"(?:^|\n)[ \t]*\d{1,3}[.)][ \t]*\Z")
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
        if not _SEGMENT_RE.fullmatch(parts[1]):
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
    name = _line(meta.get("name")) or slug
    aka = meta.get("aka") or ()
    aka = [_line(a) for a in (aka if isinstance(aka, (list, tuple)) else [aka])]
    written = _NOTE.sub(" ", name).split()
    while len(written) > 1 and normalize(written[0]) in TITLES:
        del written[0]
    words = [word.strip(_QUOTES + ",") for word in written]
    nicknames = [
        bare for bare, word in zip(words, written) if word[0] in _QUOTES and bare
    ]
    # `acquaint new` puts every word of a name in the aka: those are not what somebody is
    # called beside it
    own = {normalize(word) for word in name.split()}
    usual = [w for w in words if len(normalize(w)) > 1 and w not in nicknames]
    alone = {normalize(word) for word in usual}
    forms = [slug, name, " ".join(words), " ".join(usual), *nicknames]
    forms += [a for a in aka if normalize(a) not in own]
    return Named(
        slug,
        name if _is_plain(name) else "",
        tuple(dict.fromkeys(f for f in forms if normalize(f) not in alone)),
        tuple(usual[:1]),
        tuple(word for word in usual[1:] if normalize(word) not in PARTICLES),
    )


def _is_plain(name: str) -> bool:
    """Whether a name is only a name, so that it can be printed into a prompt."""
    words = name.split()
    return (
        bool(_PLAIN_NAME.fullmatch(name))
        and len(words) <= MAX_NAME_WORDS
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
    found = _FRONTMATTER.match(normalize_newlines(text))
    meta = yaml.load(found.group(1), Loader=_LOADER) if found else None  # a SafeLoader
    return meta if isinstance(meta, dict) else {}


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
    said: dict[tuple[str, ...], str] = {}
    prompt = unicodedata.normalize("NFC", prompt[:MAX_PROMPT]).translate(_HYPHENS)
    for written, key, capital in _runs(_CODE.sub(" ` ", prompt), owners):
        needed = 2 if key[0] in ORDINARY and written not in slugs else needs[key]
        if capital < needed:
            continue
        found = list(owners[key].values())
        who = tuple(p.slug for p in found)
        if who in said:
            continue
        refs = [
            f"person:{p.slug} ({p.name})" if p.name else f"person:{p.slug}"
            for p in found[:MAX_LINES]
        ]
        if len(found) > MAX_LINES:
            refs.append(f"{len(found) - MAX_LINES} more")
        said[who] = (
            f'acquaint: "{written}" is {refs[0]}'
            if len(refs) == 1
            else f'acquaint: "{written}" may be {" or ".join(refs)}: ask which'
        )
    return list(said.values()) if len(said) <= MAX_LINES else []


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
) -> Iterator[tuple[str, tuple[str, ...], int]]:
    """The runs of words of the prompt that are in ``known``: as written, as compared, and
    their capital: 0 for none, 1 for the one a sentence starts with, 2 for one that says it
    is a name. A run is words with spaces between them (or the full stop of a title or an
    initial), and no part of a path, an address or a handle."""
    words = list(_WORD.finditer(prompt))
    longest = [1] * len(words)  # how many words from here on may be one name
    for at in range(len(words) - 2, -1, -1):
        between = prompt[words[at].end() : words[at + 1].start()]
        if _is_short(words[at].group()):
            between = between.removeprefix(".")
        if not between.strip(" \t"):
            longest[at] = min(MAX_WORDS, longest[at + 1] + 1)
    at = 0
    while at < len(words):
        for count in range(longest[at], 0, -1):
            run = words[at : at + count]
            written = _POSSESSIVE.sub("", prompt[run[0].start() : run[-1].end()])
            key = _key(written)
            if key not in known:  # "Ada B. Lovelace" is Ada Lovelace
                middle = (word for word in key[1:-1] if len(word) > 1)
                key = (*key[:1], *middle, *key[-1:])
            if key not in known or not _stands_alone(
                prompt, run[0].start(), run[-1].end()
            ):
                continue
            capitals = [word.group()[0].isupper() for word in run]
            first = 1 if _starts(prompt, run[0]) else 2
            yield written, key, 2 if any(capitals[1:]) else first * capitals[0]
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
    at = word.start()
    while at and prompt[at - 1] in _OPENERS:
        at -= 1
    if not at or prompt[at - 1] in "!?:|\n\u2026":
        return True
    if prompt[at - 1] not in ".)":
        return False
    before = prompt[max(0, at - 12) : at]
    if prompt[at - 1] == ")":
        return bool(_NUMBERED.search(before))
    last = re.search(r"[^\W_]+(?=\.\Z)", before)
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
        if said["enabled"]:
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
