"""Finding a name in free text, however it is written: the matcher behind caller mode.

:class:`Names` holds the forms that must not be seen; :meth:`Names.found_in` says whether a
text has one of them. It is tuned for one error only (see ``error_costs`` in
``acquaint/data/callers.yaml``): a harmless text that is hidden costs little, a name that is
shown costs a lot.

A name is found whatever its case, accents, German umlaut spelling, possessive or plural,
with its words joined, hyphenated, spaced out or broken over a line, inside a longer word
(from five letters), in a URL or an HTML entity, and with letters of another alphabet that
look the same. A word that mixes alphabets counts as a name, since it cannot be compared.

It cannot find a name nobody recorded, a nickname missing from the record, a misspelling, a
short name glued to other letters (``edproject``), digits in place of letters, a name spelled
out in another alphabet, or a description that names nobody.

>>> hidden = Names(["Zoë Quillfeather"], parts=["Zoë Quillfeather"])
>>> [hidden.found_in(t) for t in ("asked ZOE", "quill-\\nfeather's plan", "zoe_quillfeather", "zoology")]
[True, True, True, False]
>>> hidden.found_in("Zoe Page agreed", allowed=Names(["Zoe Page"], exact=True))
False
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache, lru_cache
from urllib.parse import unquote

from acquaint.resources import data_yaml

__all__ = ["Names", "compact", "policy_words", "words"]

#: Letters of other alphabets that look like a Latin one, by the case they are written in.
#: Anything else that mixes with Latin letters in one word is caught by :func:`_mixed`.
_LOOK_ALIKE = {
    **dict(zip("авекмнорстухіјѕԁԛԝһӏьгп", "abekmhopctyxijsdqwhlbrn", strict=True)),
    **dict(zip("АВЕКМНОРСТУХІЈЅԚԜҺӀЬ", "abekmhopctyxijsqwhlb", strict=True)),
    **dict(zip("αβγεηικνορτυχωϲϳ", "abyenikvoptuxwcj", strict=True)),
    **dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧϹͿ", "abezhikmnoptyxcj", strict=True)),
    **{"ı": "i", "ɑ": "a", "ɡ": "g", "ß": "ss", "ẞ": "ss", "æ": "ae", "Æ": "ae"},
    **{"œ": "oe", "Œ": "oe", "þ": "th", "Þ": "th", "ð": "d", "Ð": "d", "ſ": "s"},
}
#: The Latin letter in a character's Unicode name: ø, ł, small capitals, letters in circles.
_NAMED_LETTER = re.compile(
    r"(?:LATIN (?:(?:SMALL|CAPITAL) )?LETTER (?:SMALL CAPITAL )?|INDICATOR SYMBOL LETTER )"
    r"([A-Z])(?: WITH .*)?$"
)
#: Alphabets whose letters pass for Latin ones.
_ALPHABETS = ("CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "COPTIC", "LISU", "DESERET")
#: Scripts written without spaces between words (from Thai to Khmer, then CJK and after).
_SPACELESS = ((0x0E00, 0x0FFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x2E80, 0x10FFFF))
_UMLAUTS = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "Ä": "Ae",
        "Ö": "Oe",
        "Ü": "Ue",
        "ø": "oe",
        "Ø": "Oe",
    }
)
#: Marks between two letters with no space (``Quill$feather``), or a hyphen that ends a line.
_JOINERS = re.compile(r"(?<=\w)(?:[-‐-―]\s*|(?:[^\w\s]|_)+)(?=\w)")
_DIGIT_GAPS = re.compile(r"(?<=\d)[\s().\-/]+(?=\d)")
#: What is not seen once a text is rendered: HTML tags, attributes in braces, footnote marks, and all of a Markdown link but its words.
_MARKUP = re.compile(
    r"</?[A-Za-z][^<>]{0,200}>|\{[^{}\n]{0,200}\}|\[\^[^\[\]]{0,40}\]"
    r"|\[(?=[^\[\]]*\]\()|\]\([^()\s]*\)"
)
_ARTICLE = re.compile(r"^\s*(?:the|an?)\s+(?=\S+\s+\S)", re.IGNORECASE)
_APOSTROPHES = "'’ʼ`"
_MAX_SPAN = 12


@cache
def policy_words(name: str) -> frozenset[str]:
    """One word list of ``acquaint/data/callers.yaml``."""
    return frozenset(data_yaml("callers.yaml")[name].split())


@cache
def _limit(name: str) -> int:
    return data_yaml("callers.yaml")["limits"][name]


@lru_cache(maxsize=4096)
def _fold(char: str) -> str:
    """One character as compared: lowercase Latin where it looks like it, ``""`` when it cannot be seen."""
    if char in _LOOK_ALIKE:
        return _LOOK_ALIKE[char]
    if char.isascii():
        return char.lower()
    if unicodedata.category(char) in ("Cf", "Mn", "Me"):
        return ""
    folded = ""
    for part in unicodedata.normalize("NFKD", char):
        if part in _LOOK_ALIKE:
            folded += _LOOK_ALIKE[part]
        elif part.isascii():
            folded += part.lower()
        elif unicodedata.category(part) not in ("Cf", "Mn", "Me"):
            named = _NAMED_LETTER.search(unicodedata.name(part, ""))
            folded += named.group(1).lower() if named else part.casefold()
    return folded


@lru_cache(maxsize=4096)
def _alphabet(char: str) -> str:
    """``latin``, ``other`` (an alphabet that passes for it) or ``""``."""
    if char.isascii():
        return "latin" if char.isalpha() else ""
    name = unicodedata.name(char, "")
    if name.startswith("LATIN"):
        return "latin"
    return "other" if name.startswith(_ALPHABETS) else ""


@dataclass(frozen=True)
class _Word:
    text: str
    start: int
    end: int
    capital: bool
    mixed: bool


def _words(text: str) -> list[_Word]:
    """The words of ``text``, folded, with where they stand; a possessive ``'s`` belongs to the word before it."""
    found: list[_Word] = []
    letters: list[str] = []
    start = 0

    def close(end: int) -> None:
        if not letters:
            return
        folded = "".join(map(_fold, letters))
        possessive = (
            folded == "s"
            and found
            and start == found[-1].end + 1
            and text[start - 1] in _APOSTROPHES
        )
        if possessive:
            last = found[-1]
            found[-1] = _Word(last.text, last.start, end, last.capital, last.mixed)
        elif folded:
            first = unicodedata.normalize("NFKD", letters[0])[0]
            kinds = {_alphabet(c) for c in letters}
            found.append(
                _Word(folded, start, end, first.isupper(), {"latin", "other"} <= kinds)
            )
        letters.clear()

    for index, char in enumerate(text):
        folded = _fold(char)
        if folded and folded.isalnum():
            if not letters:
                start = index
            letters.append(char)
        elif folded:  # a mark that is seen ends the word; one that is not seen does not
            close(index)
    close(len(text))
    return found


def words(text: str) -> list[str]:
    """The words of a text as they are compared.

    >>> words("Zoë's O’Brien-Łuk")
    ['zoe', 'o', 'brien', 'luk']
    """
    return [w.text for w in _words(text)]


def compact(text: str) -> str:
    """A name as compared when its spacing is ignored.

    >>> compact("Zoë Quill-Feather")
    'zoequillfeather'
    """
    return "".join(words(text))


def _split_humps(text: str) -> str:
    """``ZoePage2026`` as ``Zoe Page 2026``, and ``ZOEpage`` as ``ZOE page``."""
    out = []
    for earlier, before, char in zip("  " + text, " " + text, text):
        hump = before.islower() and char.isupper()
        shout = earlier.isupper() and before.isupper() and char.islower()
        number = (
            before.isalnum() and char.isalnum() and before.isdigit() != char.isdigit()
        )
        if hump or shout or number:
            out.append(" ")
        out.append(char)
    return "".join(out)


def _readings(text: str) -> Iterator[str]:
    """The ways one text can be read, each once: as written, decoded, and with its words joined or split."""
    decoded = text
    for _ in range(3):  # an entity inside a percent escape, or the other way round
        decoded = html.unescape(unquote(decoded))
    seen = set()
    for base in (text, decoded, decoded.replace("+", " "), _MARKUP.sub("", decoded)):
        for reading in (
            base,
            _split_humps(base),
            _JOINERS.sub("", base),
            _DIGIT_GAPS.sub("", base),
        ):
            if reading not in seen:
                seen.add(reading)
                yield reading


def _spellings(form: str) -> set[str]:
    """A recorded form and the other ways to spell its letters (``Müller``, ``Mueller``, ``Muller``; a look-alike can differ by case)."""
    plain = form
    for pair, letter in (("ae", "a"), ("oe", "o"), ("ue", "u")):
        plain = re.sub(pair, letter, plain, flags=re.IGNORECASE)
    return {
        form,
        form.translate(_UMLAUTS),
        plain,
        form.lower(),
        form.upper(),
        form.title(),
    }


def _is_spaceless(text: str) -> bool:
    return not text.isascii() and any(
        low <= ord(c) <= high for c in text for low, high in _SPACELESS
    )


def singulars(text: str) -> Iterator[str]:
    """A word, and what it may be the plural of."""
    yield text
    if text.endswith("ies"):
        yield text[:-3] + "y"
    for ending in ("s", "es"):
        if text.endswith(ending):
            yield text[: -len(ending)]


def _is_plain(word: str) -> bool:
    """Whether a word of a title is plain English (``title_common``, ``not_alone``), in the singular or not."""
    plain = policy_words("title_common") | policy_words("not_alone")
    return any(form in plain for form in singulars(word))


class Names:
    """A set of names to look for in text.

    ``whole`` are forms that name somebody as they stand (a full name, an alias, a handle, an
    email). ``parts`` are names whose every word counts by itself too (``Zoë``, ``Page``), less
    the words that name nobody (``not_alone``); a name made only of those (``Al Do``), and the
    first word of a ``given`` name (``Van Bracken``), count with a capital. ``titles`` are the
    names of orgs and projects: as ``parts``, but a plain English word of one
    (``title_common``: ``First Principles``) counts with a capital only, unless something
    else asks for it in any case. ``loose`` are forms that hold a name among other things (a
    project's codename): each word counts, less the forms in ``but``; and a loose form of one
    word may be several glued together (``zoequillfeather``), so its beginnings and ends count
    as words. ``handles`` are loose too, and their ``handle_words`` (``dev``) count for nothing;
    in ``title_handles`` (the domain of an org or a project), plain words follow the rule of
    titles, the glued ones too (``firstprinciples``). ``exact`` keeps to the forms as written, with no search inside longer words:
    right for what may be *shown*.

    >>> handles = Names(handles=["zoe.quillfeather_dev", "zoebracken"])
    >>> [handles.found_in(t) for t in ("Quillfeather", "for Bracken", "the dev team")]
    [True, True, False]
    >>> title = Names(["Open Quill"], titles=["Open Quill"])
    >>> [title.found_in(t) for t in ("the quill plan", "ask Open", "an open door", "open quill")]
    [True, True, False, True]
    """

    def __init__(
        self,
        whole: Iterable[str] = (),
        parts: Iterable[str] = (),
        *,
        given: Iterable[str] = (),
        titles: Iterable[str] = (),
        loose: Iterable[str] = (),
        handles: Iterable[str] = (),
        title_handles: Iterable[str] = (),
        but: frozenset[str] = frozenset(),
        exact: bool = False,
    ):
        self._forms: set[str] = set()
        self._sequences: set[tuple[str, ...]] = set()
        self._spaceless: set[str] = set()
        self._inside: dict[str, set[str]] = {}
        self._pieces: set[str] = set()
        self._capital_pieces: set[str] = set()  # those that count with a capital only
        self._capital: set[str] = set()  # words that count with a capital only
        self._capital_runs: set[str] = set()  # and words that do so side by side
        self._any_case: set[str] = set()  # what some name asks for in any case
        self._exact = exact
        self._least = _limit("substring_from")
        for form in whole:
            for spelling in _spellings(str(form)):
                self._add(words(spelling))
                self._add(words(_ARTICLE.sub("", spelling)))  # "the bird project"
        nobody = policy_words("not_alone")
        names = [(str(name), False) for name in parts]
        for name, title in [*names, *((str(name), True) for name in titles)]:
            for spelling in _spellings(name):
                found = [w for w in words(spelling) if len(w) > 1 and not w.isdigit()]
                for word in [w for w in found if w not in nobody] or found:
                    self._add([word], capital=title and _is_plain(word))
                self._add_runs(words(spelling), title=title)
        for name in given:
            if (found := words(str(name))) and found[0] in policy_words("given_too"):
                self._add(found[:1])
        for form in loose:
            self._add_loose(str(form), nobody, but)
        nobody = nobody | policy_words("handle_words")
        for form in handles:
            self._add_loose(str(form), nobody, but)
        for form in title_handles:
            self._add_loose(str(form), nobody, but, title=True)
        self._capital_pieces -= self._pieces
        self._capital -= self._any_case
        self._capital_runs -= self._any_case
        self._longest = max(map(len, self._forms), default=0)

    @property
    def forms(self) -> frozenset[str]:
        """The forms looked for, compacted."""
        return frozenset(self._forms)

    @property
    def words_in_any_case(self) -> frozenset[str]:
        """The single words looked for whatever their case."""
        return frozenset(s[0] for s in self._sequences if len(s) == 1 and s[0] in self._any_case)  # fmt: skip

    def _add_runs(self, found: list[str], *, title: bool = False) -> None:
        """Neighbouring words of a name written as one: ``Jeanluc``, ``ODea``. In a title, plain words side by side (``open science``) count with a capital, or written as one."""
        common = policy_words("not_alone") | policy_words("capital_only")
        for i in range(len(found)):
            for j in range(i + 2, min(len(found), i + 4) + 1):
                if any(len(w) > 1 and w not in common for w in found[i:j]):
                    self._add(found[i:j], capital=title and all(map(_is_plain, found[i:j])))  # fmt: skip

    def _add_loose(
        self,
        form: str,
        nobody: frozenset[str],
        but: frozenset[str],
        *,
        title: bool = False,
    ) -> None:
        for spelling in _spellings(form) | {_split_humps(form)}:
            found = [w for w in words(spelling) if not w.isdigit()]
            for word in found:
                if len(word) > 1 and word not in nobody and word not in but:
                    self._add([word], capital=len(word) == 2 or (title and _is_plain(word)))  # fmt: skip
            self._add_runs(found, title=title)
            if len(found) == 1 and len(word := found[0]) > self._least + 1:
                cuts = range(self._least, len(word))
                pieces = {p for k in cuts for p in (word[:k], word[-k:])}
                pieces -= nobody | but | policy_words("capital_only")
                plain = {p for p in {word, *pieces} if title and _is_plain(p)}
                plain = {s for p in plain for s in singulars(p)}  # `principl` too
                self._capital_pieces |= pieces & plain
                self._pieces |= pieces - plain

    def _add(self, sequence: list[str], *, capital: bool = False) -> None:
        form = "".join(sequence)
        if not form:
            return
        common = form in policy_words("capital_only") or form in policy_words("not_alone")
        self._forms.add(form)
        self._sequences.add(tuple(sequence))
        if len(sequence) == 1 and (len(form) == 1 or common):
            self._capital.add(form)
            return
        if not capital:
            self._any_case.add(form)
        elif len(sequence) == 1:
            self._capital.add(form)
            return
        else:
            self._capital_runs.add(form)
        if _is_spaceless(form):
            self._spaceless.add(form)
        elif len(form) >= self._least:
            self._inside.setdefault(form[: self._least], set()).add(form)

    def __bool__(self) -> bool:
        return bool(self._forms)

    def __contains__(self, name: str) -> bool:
        """Whether this very name is one of the forms, spacing and spelling aside."""
        return compact(name) in self._forms

    def _spans(self, found: list[_Word]) -> Iterator[tuple[int, int]]:
        """Where a form stands among the words of a text."""
        for i, first in enumerate(found):
            joined = ""
            for j in range(i, min(i + _MAX_SPAN, len(found))):
                joined += found[j].text
                if len(joined) > self._longest + 3:
                    break
                form = next((s for s in singulars(joined) if s in self._forms), None)
                if form is None:
                    continue
                if form in self._capital and not self._exact and i == j and not first.capital:  # fmt: skip
                    continue
                if form in self._capital_runs and i < j and not any(w.capital for w in found[i : j + 1]):  # fmt: skip
                    continue
                run = [w.text for w in found[i : j + 1]]
                if (
                    i == j
                    or self._exact
                    or len(form) >= self._least
                    or tuple(run) in self._sequences
                    or all(len(w) == 1 for w in run)
                ):
                    yield first.start, found[j].end
            if self._exact:
                continue
            word = first.text
            if any(form in word for form in self._spaceless):
                yield first.start, first.end
            if any(
                s in self._pieces or (first.capital and s in self._capital_pieces)
                for s in singulars(word)
            ):
                yield first.start, first.end
            for k in range(len(word) - self._least + 1):
                if any(word.startswith(form, k) for form in self._inside.get(word[k : k + self._least], ())):  # fmt: skip
                    yield first.start, first.end
                    break

    def found_in(self, text: str, *, allowed: Names | None = None) -> bool:
        """Whether ``text`` has one of these names, other than wholly inside a name that is ``allowed``."""
        for reading in _readings(str(text)):
            found = _words(reading)
            if any(word.mixed for word in found):
                return True
            hits = list(self._spans(found))
            if not hits:
                continue
            shown = list(allowed._spans(found)) if allowed else []
            if any(not any(a <= s and e <= b for a, b in shown) for s, e in hits):
                return True
        return False
