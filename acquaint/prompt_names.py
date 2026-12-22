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

import json
import re
import sys
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from acquaint.lookup import normalize
from acquaint.records import normalize_newlines
from acquaint.store import ENTRY_FILE, KIND_DIRS, config_path, data_dir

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
#: with a capital that does not merely start a sentence.
ORDINARY = frozenset(
    "ace amber angel april art august autumn bay bill bishop brook buck cash chance "
    "chase christian clay cliff cole crystal daisy dale dawn dean dollar drew earnest "
    "eve faith flora ford frank gene gin glen grace grant guy hale harmony hazel heath "
    "heather hope hunter iris ivy jack jade jasmine jean jewel joy june king lance "
    "lane lily mark mason max may melody mercy miles misty nick olive opal pat patience "
    "pearl penny piper pierce poppy ray reed rich rob robin rose ruby rusty sage sandy "
    "sky sterling stone storm sue summer sunny tiffany trinity van victor violet wade "
    "ward warren will willow winter wren".split()
)

_WORD = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*")
_POSSESSIVE = re.compile(r"['\u2019]s\Z")
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
#: What comes before a word that starts a sentence.
_STARTS = re.compile(r"(?:\A|[.!?:\n])[\s\"'(\u201c\u2018*>-]*\Z")
#: PyYAML's C parser reads the same YAML ten times faster, where it was built.
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@dataclass(frozen=True)
class Named:
    """A person's id, the name they go by, and everything they are called."""

    slug: str
    name: str
    forms: tuple[str, ...]


def names_in(files: Mapping[str, str]) -> Iterator[Named]:
    """Every person's names, from the store's ``files``: the id, the name and its parts,
    and the ``aka`` of the entry file. Handles are left out: they are not what a prompt
    calls somebody, and many are ordinary words."""
    folder = KIND_DIRS["person"]
    for path in files:
        parts = path.split("/")
        if len(parts) != 3 or parts[0] != folder or parts[2] != ENTRY_FILE:
            continue
        try:
            meta = _frontmatter(files[path])
        except Exception:  # noqa: BLE001 -- one record is never worth a prompt; lint reports it
            continue
        name = _line(meta.get("name")) or parts[1]
        aka = meta.get("aka") or ()
        aka = aka if isinstance(aka, (list, tuple)) else [aka]
        forms = [parts[1], name, *name.split(), *(_line(a) for a in aka)]
        yield Named(parts[1], name, tuple(dict.fromkeys(f for f in forms if f)))


def entry_files(root: Path) -> dict[str, str]:
    """The people's entry files under a data root, by their path in the store. Read
    directly: opening the store takes longer than all of this, and a prompt waits."""
    folder = KIND_DIRS["person"]
    found = {}
    for person in sorted((root / folder).iterdir()):
        entry = person / ENTRY_FILE
        if person.is_symlink() or entry.is_symlink() or not entry.is_file():
            continue
        text = entry.read_bytes()[:MAX_ENTRY].decode("utf-8", "replace")
        found[f"{folder}/{person.name}/{ENTRY_FILE}"] = text
    return found


def _frontmatter(text: str) -> dict:
    found = _FRONTMATTER.match(normalize_newlines(text))
    meta = yaml.load(found.group(1), Loader=_LOADER) if found else None  # a SafeLoader
    return meta if isinstance(meta, dict) else {}


def _line(value: Any) -> str:
    """``value`` on one line, of the characters that print: it goes into a prompt."""
    text = " ".join(str(value if value is not None else "").split())
    return "".join(c for c in text if c.isprintable())[:80]


def lines_for(
    prompt: str, people: Iterator[Named], *, ignore: Collection[str] = ()
) -> list[str]:
    """One line for each name of the prompt that is somebody's, in the order they come.

    The longest run of words wins ("Ada Lovelace" is one name, not two), and a name that
    several people have is given with all of them, to be asked about, never picked.
    """
    owners: dict[str, list[Named]] = {}
    for person in people:
        for key in dict.fromkeys(normalize(form) for form in person.forms):
            if len(key) >= MIN_LETTERS:
                owners.setdefault(key, []).append(person)
    left_out = {normalize(word) for word in ignore}
    said: dict[tuple[str, ...], str] = {}
    for written, key in _runs(prompt[:MAX_PROMPT], owners, left_out):
        found = owners[key]
        who = tuple(p.slug for p in found)
        if who in said:
            continue
        refs = [f"person:{p.slug} ({p.name})" for p in found[:MAX_LINES]]
        said[who] = (
            f'acquaint: "{written}" is {refs[0]}'
            if len(refs) == 1
            else f'acquaint: "{written}" may be {" or ".join(refs)}: ask which'
        )
    return list(said.values()) if len(said) <= MAX_LINES else []


def _runs(
    prompt: str, known: Collection[str], left_out: Collection[str]
) -> Iterator[tuple[str, str]]:
    """The runs of words of the prompt that are in ``known``: as written, and as compared."""
    words = list(_WORD.finditer(prompt))
    at = 0
    while at < len(words):
        for count in range(min(MAX_WORDS, len(words) - at), 0, -1):
            first, last = words[at], words[at + count - 1]
            written = _POSSESSIVE.sub("", prompt[first.start() : last.end()])
            key = normalize(written)
            if "\n" in written or key in left_out or key not in known:
                continue
            if count == 1 and not _is_a_name(prompt, first, key):
                continue
            yield written, key
            at += count - 1
            break
        at += 1


def _is_a_name(prompt: str, word: re.Match, key: str) -> bool:
    """Whether a word alone is meant as a name: an ordinary word only when its capital is
    not the one a sentence starts with, and never a part of a path, address or handle."""
    before, after = prompt[: word.start()], prompt[word.end() :]
    if re.search(r"[\w/@.\\#$-]\Z", before):
        return False
    if re.match(r"[/@\\_=(]|\.\w", after):
        return False
    if key not in ORDINARY:
        return True
    return word.group(0)[0].isupper() and not _STARTS.search(before)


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
    except Exception:  # noqa: BLE001 -- a prompt is never held up, or filled, by this
        pass


if __name__ == "__main__":
    main()
