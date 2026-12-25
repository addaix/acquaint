"""How far a person's contributions are known: one level the operator set, read by handle.

A tool that triages issues and pull requests from outside asks this of an author's handle
(``github:octocat``). The level says how a triage may weigh an item; it lowers no check: a
screen for hostile input runs on a trusted person's contribution as on a stranger's.

It is not a disclosure tier (:mod:`acquaint.trust`): what somebody may be *told* and how
their *contributions* are weighed are set apart, and neither changes the other.

``contributor.yaml`` beside a person's entry file, written by ``acquaint trust-set`` only::

    trust: trusted            # or known; no file: unknown
    covers: [github:octocat]  # their usable handles when it was set
    recorded: '2026-01-31'
    source: operator

``covers`` is the guard. Handles are recorded by agents too, so one added after the
operator set the level does not inherit it: it reads as unknown until the operator sets
the level again and sees it in the list. That holds for a handle that was covered, was
removed or made inactive, and is recorded again (a freed login can have a new owner):
recording it takes it off the list (:func:`uncover`). Anything unreadable or unsourced is
unknown.

>>> text = "trust: trusted\\ncovers: [github:octocat]\\nsource: operator\\n"
>>> read_level(text), read_level(text)["covers"]
({'level': 'trusted', 'covers': ['github:octocat'], 'recorded': None, 'problem': None}, ['github:octocat'])
>>> read_level("trust: admin\\nsource: operator\\n")["problem"]
"trust is 'admin'; use one of trusted, known"
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from typing import Any, NamedTuple

from acquaint.asks import ledger_lock
from acquaint.lookup import USABLE_STATUSES, identity_status, normalise_handle
from acquaint.records import (
    KeyBeside,
    dump_yaml,
    keys_beside,
    load_yaml,
    load_yaml_audited,
    rows_read_wrong,
    source_kind,
)
from acquaint.store import ENTRY_FILE, UNREADABLE, AcquaintError, Entity, Store

__all__ = [
    "CONTRIBUTOR_FILE",
    "LEVELS",
    "UNKNOWN",
    "covered",
    "handles_of",
    "read_level",
    "set_level",
    "uncover",
    "unread_identities",
    "unseen_identities",
]

CONTRIBUTOR_FILE = "contributor.yaml"
#: What the operator can say, most known first.
LEVELS = ("trusted", "known")
#: The level of anyone else. Setting it takes the level away.
UNKNOWN = "unknown"
_PERSON = "person"
_HEADER = "# Set by the operator with `acquaint trust-set`. It lowers no check.\n"


def read_level(text: str) -> dict[str, Any]:
    """``{level, covers, recorded, problem}`` of a ``contributor.yaml``; :data:`UNKNOWN` with
    the ``problem`` when it does not say a level the operator set. ``trust: unknown`` is no
    problem: it reads as no level, with the handles it may still list."""

    def unknown(problem: str | None) -> dict[str, Any]:
        return {"level": UNKNOWN, "covers": [], "recorded": None, "problem": problem}

    if not text.strip():
        return unknown(None)
    data, errors, odd_keys = load_yaml_audited(text)
    if errors or UNREADABLE in text:
        return unknown((errors or ["not valid UTF-8"])[0])
    if twice := [key for kind, key in odd_keys if kind == "duplicate"]:
        return unknown(f"it says {twice[0]!r} twice")
    if not isinstance(data, dict):
        return unknown("it should be a mapping with 'trust', 'covers' and 'source'")
    level, covers = data.get("trust"), data.get("covers")
    if level == UNKNOWN and covers is None:
        return unknown(None)  # written by hand: no level, and no handle to take off it
    if level not in (*LEVELS, UNKNOWN):
        return unknown(f"trust is {level!r}; use one of {', '.join(LEVELS)}")
    if level != UNKNOWN and source_kind(str(data.get("source") or "")) != "operator":
        return unknown(
            f"source is {data.get('source')!r}; only the operator sets a level"
        )
    if not isinstance(covers, list) or not all(isinstance(h, str) for h in covers):
        return unknown("covers should list the handles it was set for")
    recorded = data.get("recorded")
    return {
        "level": level,
        "covers": covers,
        "recorded": None if recorded is None else str(recorded),
        "problem": None,
    }


def _handle(platform: Any, value: Any) -> str:
    platform = str(platform or "").strip().lower()
    return f"{platform}:{normalise_handle(platform, str(value or ''))}"


def handles_of(entity: Entity) -> list[str]:
    """The person's usable handles (``platform:value``, as they are compared), each once."""
    return list(
        dict.fromkeys(
            _handle(i.get("platform"), i.get("value"))
            for i in entity.identities
            if i.get("platform")
            and i.get("value")
            and identity_status(i) in USABLE_STATUSES
        )
    )


def evidence_of(entity: Entity, handle: str) -> str:
    """What shows that a usable handle is the person's, as it was recorded."""
    for identity in entity.identities:
        if (
            _handle(identity.get("platform"), identity.get("value")) == handle
            and identity_status(identity) in USABLE_STATUSES
        ):
            return str(identity.get("evidence") or identity.get("source") or "unrecorded")
    return "unrecorded"


_IDENTITIES = "identities.yaml"
_ROWS = "identities"
#: The keys of an entry that say whose handle it is; nothing else in it can hide one.
_DECISIVE = ("platform", "value", "status")
#: The one key a file without entries may have and still hold no handle.
_SCHEMA = "schema"


class _Doubt(NamedTuple):
    """What is wrong in an ``identities.yaml``, and whether a value written there may not be
    read at all. ``forms`` are the values it can be about, when that is known: a number as
    it was typed, and as it is read."""

    message: str
    loses_value: bool = True
    forms: tuple[str, ...] = ()
    #: Texts nobody reads: a doubt only about a handle that one of them names, and never
    #: about one of the person whose file it is.
    within: tuple[str, ...] = ()
    #: The one platform ``within`` is a handle of, when an entry says it plainly.
    platform: str | None = None


def _misread(entry: Any) -> list[_Doubt]:
    """Why an entry of ``identities.yaml`` may not say the handle that was written there.

    >>> _misread({"platform": "github", "value": 7, "note": "a \ufffd"})
    []
    >>> [doubt.message for doubt in _misread({"platform": "github", "Value": "octocat"})]
    ["'Value' is not a key that is read", "an entry has no 'value'"]
    """
    if entry is None:  # a dash with nothing after it
        return []
    if not isinstance(entry, dict):
        return [_Doubt("an entry is not a mapping")]
    found = _misspelt(entry, _DECISIVE)
    for key in ("platform", "value"):
        if entry.get(key) is None or not str(entry[key]).strip():
            # an empty value loses nothing that was written
            found.append(
                _Doubt(f"an entry has no {key!r}", key == "value" and key not in entry)
            )
    for key in _DECISIVE:
        given = entry.get(key)
        # bool is an int: `value: no` is read as False. A value may be a number
        no_text = (bool, list, dict) if key == "value" else (bool, float, list, dict)
        if isinstance(given, no_text):
            wrong = "text; quote it"
        elif UNREADABLE in str(given):
            wrong = "valid UTF-8"
        else:
            continue
        found.append(_Doubt(f"the {key} of an entry is not {wrong}", key == "value"))
    return found


#: One word with a letter in it: a handle as it is compared.
_ONE_WORD = re.compile(r"@?(?=[\d\W_]*[^\d\W_])[\w.#~+-]+")
#: Where a handle is a domain name, and its first word is what people write.
_BY_DOMAIN = "bluesky"
#: Where a handle of one word may be written another way too.
_READ_TWO_WAYS = (_BY_DOMAIN, "twitter")
#: Where ``owner/name`` is a repository, a model, an image or a package.
_CODE_HOSTS = "github|gitlab|codeberg|bitbucket|huggingface|dockerhub|docker|npm"
_BELOW = r"(?:[/#?][^\s,;|]*)?"
#: ``owner/name`` on a code host, or a page of it, but not the page of a person.
_REPOSITORY = (
    rf"(?!(?:users?|orgs?|groups|people|sponsors|in|u)/)@?[\w.-]+/[\w.-]+{_BELOW}"
)
_REPOSITORY_AT = (
    r"(?:[\w+]+://)?(?:"
    rf"(?:git@|www\.|gist\.)?(?:{_CODE_HOSTS})(?:\.[\w-]+)+[/:]{_REPOSITORY}"
    rf"|[\w-]+\.(?:github|gitlab)\.io/[\w.-]+{_BELOW})"  # its documentation
)


#: Two names of one platform: the second is how it is compared.
_OTHER_NAMES = {"x": "twitter"}
#: Where a platform's handles have an address whose host does not have its name.
_HOSTS = {
    "bluesky": ("bsky.app", "bsky.social"),
    "facebook": ("fb.com", "fb.me", "m.me"),
    "github": ("github.io",),
    "gitlab": ("gitlab.io",),
    "huggingface": ("hf.co",),
    "instagram": ("instagr.am", "ig.me"),
    "signal": ("signal.me",),
    "telegram": ("t.me", "telegram.me", "telegram.dog"),
    "twitter": ("x.com", "twitter.com"),
    "whatsapp": ("wa.me",),
}
#: A host that has a page per person, written without its scheme: one word, and yet an address.
_ONE_S_HOST = re.compile(
    r"[\w-]+\.(?:github\.io|gitlab\.io|bsky\.social|t\.me)", re.I | re.A
)
#: Where a handle can be a telephone number.
_BY_NUMBER = frozenset(
    "phone tel mobile cell sms whatsapp signal telegram imessage viber".split()
)
#: The fewest digits that are compared as a telephone number.
_NUMBER_DIGITS = 7


def _platform(name: Any) -> str:
    """A platform as two names of it are compared.

    >>> _platform("X"), _platform(" GitHub ")
    ('twitter', 'github')
    """
    name = str(name or "").strip().lower()
    return _OTHER_NAMES.get(name, name)


def _is_on(platform: str, text: str) -> bool:
    """Whether a text has an address on a platform.

    >>> [_is_on("telegram", t) for t in ("https://t.me/ada", "ada.t.me", "https://at.me/ada", "t.me.example.org/ada")]
    [True, True, False, False]
    """
    text = text.lower()
    if re.search(rf"\b{re.escape(platform)}\.\w+/", text):
        return True
    hosts = "|".join(map(re.escape, _HOSTS.get(platform, ())))
    return bool(hosts) and bool(
        re.search(rf"(?<![\w-])(?:{hosts})(?::\d+)?(?:[/?#]|$|(?=[\s,;|)\]]))", text)
    )


def _names_number(text: str, value: str) -> bool:
    """Whether a text has the telephone number ``value``, with or without the code of a country on either side. Without one, the number may be of any country.

    >>> [_names_number(t, "+33612345678") for t in ("06 12 34 56 78", "+33 612345678", "+44 612345678", "0712345678")]
    [True, True, False, False]
    >>> [_names_number(t, "0612345678") for t in ("+33 (0)6 12-34-56-78", "0033612345678", "+3361234567")]
    [True, True, False]
    """
    plain = re.sub(r"\(0\)|[^\d+]", "", value)
    is_abroad = plain.startswith(("+", "00"))
    digits = plain.lstrip("+0")
    if len(digits) < _NUMBER_DIGITS or not digits.isdecimal():
        return False
    text = _DATE.sub(" ", text.lower()).replace("(0)", "")

    def said(number: str, before: str = "") -> Iterator[re.Match]:
        spaced = r"[\W_]{0,3}".join(number)
        return re.finditer(rf"(?<!\d){before}{spaced}(?!\d)", text)

    if any(said(digits, "0*")):
        return True
    # what is dialled at home: without the code of the country, and after a 0 (or 8, or 06)
    codes = (1,) if digits[0] in "17" else (2, 3)
    at_home = (
        [digits[n:] for n in codes] if not plain.startswith("0") or is_abroad else []
    )
    for number in at_home:
        for found in said(number, r"(?:0|8|06)?[\W_]{0,3}"):
            has_code = re.search(r"(?:\+|\b00)\d{1,3}[\W_]{0,3}$", text[max(0, found.start() - 9) : found.start()])  # fmt: skip
            if len(number) >= _NUMBER_DIGITS and not has_code:
                return True
    if is_abroad:
        return False
    trunk = re.fullmatch(r"(?:8|06)(\d{9,10})", plain)
    homes = {digits, trunk[1] if trunk else digits}
    return any(
        any(said(number, r"(?:\+|00)?[1-9]\d{0,2}[\W_]{0,3}0?")) for number in homes
    )


def _spellings(entry: Any) -> Iterator[_Doubt]:
    """The doubt that a usable entry may name a handle in other words than it is compared in:
    an address, a number with dashes, two handles. One word and one email are read as they
    are, and a repository names nobody.

    >>> def said(platform, value):
    ...     return [d.within for d in _spellings({"platform": platform, "value": value})]
    >>> said("github", "https://example.org/ada"), said("reddit", "u/ada")
    ([('https://example.org/ada',)], [('u/ada',)])
    >>> said("github", "ada"), said("email", "ada@example.org"), said("github", "ada/loom")
    ([], [], [])
    """
    if not isinstance(entry, dict) or identity_status(entry) not in USABLE_STATUSES:
        return
    platform, value = (str(entry.get(key) or "").strip() for key in ("platform", "value"))
    message = f"{value!r} may be another way to write this handle"
    if not re.fullmatch(r"[\w-]*", platform):  # more than a platform's name
        yield _Doubt(message, within=(platform, value))
        return
    on_code_host = re.fullmatch(_CODE_HOSTS, platform, re.I)
    # one mailbox has two addresses at googlemail.com
    one_email = _EMAIL.fullmatch(value) and "@googlemail." not in value.lower()
    one_word = _ONE_WORD.fullmatch(value) and not (
        _ONE_S_HOST.fullmatch(value) or _platform(platform) in _READ_TWO_WAYS
    )
    if not (
        one_word
        or one_email
        or re.fullmatch(_REPOSITORY_AT, value, re.I)
        or (on_code_host and re.fullmatch(_REPOSITORY, value, re.I))
    ):
        yield _Doubt(message, within=(value,), platform=platform.lower() or None)


def _same_first_label(one: str, other: str) -> bool:
    """Whether a bare word is the first one of a domain name.

    >>> _same_first_label("ada", "ada.example.org"), _same_first_label("ada.example.org", "ada.example.net")
    (True, False)
    """
    one, other = (str(value).lstrip("@").lower() for value in (one, other))
    is_bare = "." not in one or "." not in other
    return is_bare and one != other and one.split(".")[0] == other.split(".")[0]


def _misspelt(mapping: dict, names: tuple[str, ...]) -> list[_Doubt]:
    """The keys nobody reads that stand for one of ``names``: another case, spaces, a byte that was lost."""
    return [
        _Doubt(
            f"{key!r} is not a key that is read",
            key.strip().lower() not in ("platform", "status"),
        )
        for key in mapping
        if key not in names and (key.strip().lower() in names or UNREADABLE in key)
    ]


def _counts(
    doubt: _Doubt,
    *,
    value: Any = None,
    platform: Any = None,
    own: bool = False,
    lost_only: bool = False,
) -> bool:
    """Whether a doubt is one about the handle ``value``, or in general without one."""
    if lost_only and not doubt.loses_value:
        return False
    if doubt.within:
        if value is None or own:
            return False
        if doubt.platform is not None:  # an entry, which is read when it says it plainly
            asked = str(platform or "").strip().lower()
            if {doubt.platform, asked} <= _BY_NUMBER and any(
                _names_number(text, str(value)) for text in doubt.within
            ):
                return _handle(asked, value) not in (
                    _handle(doubt.platform, text) for text in doubt.within
                )
            if doubt.platform != asked:
                same = _platform(doubt.platform) == _platform(asked)
                return bool(asked) and any(
                    (same or _is_on(_platform(asked), text))
                    and _names_handle(text, asked, value)
                    for text in doubt.within
                )
            if _platform(asked) == _BY_DOMAIN and all(
                map(_ONE_WORD.fullmatch, (*doubt.within, str(value)))
            ):
                return any(_same_first_label(text, str(value)) for text in doubt.within)
            if _handle(asked, value) in (_handle(asked, text) for text in doubt.within):
                return False
            if "/" in str(value):  # an address is not the ones below it
                pages = [_page(t) for t in doubt.within if not re.search(r"[\s,;|]", t)]
                if pages:
                    return _page(value) in pages
        return any(_names_handle(text, platform, value) for text in doubt.within)
    return value is None or not doubt.forms or _bare(value) in map(_bare, doubt.forms)


def unread_identities(
    entity: Entity,
    *,
    lost_only: bool = False,
    value: Any = None,
    platform: Any = None,
    own: bool = False,
) -> list[str]:
    """What of an entity's ``identities.yaml`` cannot be read: handles may be missing, or read wrong.

    Only what says whose handle one is counts: a note that is damaged, or there twice,
    hides nobody. ``lost_only`` leaves out what is wrong with a platform or a status: the
    value beside it is read all the same. With the ``value`` of a handle (and its
    ``platform``), a number that is read as another counts only when it can be that handle,
    and what is written where nobody reads it counts when it names that handle, unless the
    handle is the entity's ``own``.
    """
    text = entity.text(_IDENTITIES)
    if not text and _IDENTITIES in entity.store.lost_files(entity.key):
        return [f"{_IDENTITIES}: it is a link to a file that is not there"]
    about = {"lost_only": lost_only, "value": value, "platform": platform, "own": own}
    doubts = [doubt.message for doubt in _unread(text) if _counts(doubt, **about)]
    return [f"{_IDENTITIES}: {message}" for message in dict.fromkeys(doubts)]


def keys_not_read(entity: Entity) -> list[str]:
    """The keys of an entity's ``identities.yaml`` that nobody reads, though a handle may be named there (not in a date, nor in a number with a point)."""
    text = entity.text(_IDENTITIES)
    data, errors, _ = load_yaml_audited(text)
    if errors or not isinstance(data, dict):
        return []
    return [
        beside.key
        for beside in _beside(text, data)
        if not beside.merged
        and not isinstance(data.get(beside.key), (date, bool, float))
        and not _DATE.fullmatch(str(data.get(beside.key)).lower().rstrip("z"))
    ]


def lost_by_rewriting(text: str) -> list[str]:
    """What the parts of an ``identities.yaml`` nobody reads would lose once the file is written back: a number that is read as another, and a text under a key that is there twice.

    >>> lost_by_rewriting("identities: []\\nolder: {telegram: 0123, since: 2020, share: 0.80}\\n")
    ['0123 would be written as 83; quote it']
    >>> lost_by_rewriting("identities: []\\nolder: ada\\nolder: bram\\n")
    ["'ada' would be lost: a key is there twice; keep one"]
    """
    data, errors, odd_keys = load_yaml_audited(text)
    if errors or not isinstance(data, dict):
        return []
    kept = {t for key in keys_beside(dump_yaml(data), _ROWS) for t in key.texts}
    twice = any(kind == "duplicate" for kind, _ in odd_keys)
    found = []
    for typed in (t for key in keys_beside(text, _ROWS) for t in key.texts):
        if typed in kept or typed == "<<":
            continue
        number = re.fullmatch(r"[-+]?[\d.][\w.:+-]*", typed) and load_yaml(typed)[0]
        if type(number) in (int, float):
            if not _same_number(typed, number):
                found.append(f"{typed} would be written as {number}; quote it")
                continue
            if str(number) in kept:
                continue
        if twice:
            found.append(f"{typed!r} would be lost: a key is there twice; keep one")
    return found


def _same_number(typed: str, number: float) -> bool:
    """Whether ``typed`` shows the digits of ``number``: 1_000 and 0.80 do, 0123 (83) does not."""
    if isinstance(number, int):
        return typed.replace("_", "").lstrip("+") == str(number)
    try:
        return float(typed) == number
    except ValueError:  # 12:30.5
        return False


def _page(value: Any) -> str:
    """An address as two spellings of it are compared.

    >>> _page("https://www.example.org/Ada/") == _page("example.org/ada")
    True
    """
    return re.sub(r"^(?:\w+://)?(?:www\.)?|/+$", "", str(value).strip().lower())


def _bare(value: Any) -> str:
    """A value as two spellings of one number are compared: "+33 6" and "336" are one."""
    return re.sub(r"[\s+_@-]", "", str(value)).lower()


def _holds_entries(value: Any) -> bool:
    """Whether a value looks like entries that were put under another name."""
    rows = value if isinstance(value, list) else [value]
    keys = [
        {str(k).strip().lower() for k in row} for row in rows if isinstance(row, dict)
    ]
    return any({"platform", "value"} <= found for found in keys)


_EMAIL = re.compile(r"(?<![\w.+%'-])[\w.+%'-]+@[\w-]+(?:\.[\w-]+)+")
_DATE = re.compile(r"(?<![\w-])\d{4}-\d\d-\d\d(?!-?\d)(?:[t ]\d\d:\d\d[\d:.]*)?")


def _names_handle(text: str, platform: Any, value: Any) -> bool:
    """Whether a text written by hand names a handle, in whatever way. When it may be another
    word that is spelt the same, it does.

    >>> [_names_handle(t, "github", "octo-ada") for t in ("see https://octo-ada.example.org.", "_@Octo-Ada_", "my-octo-ada")]
    [True, True, False]
    >>> [_names_handle(t, "phone", "+33612345678") for t in ("0033 (0)6 12 34 56 78", "336-123")]
    [True, False]
    >>> _names_handle("write to ada@example.org!", "email", "ada@example.org")
    True
    >>> _names_handle("since 2026-12-24", "telegram", "2026")
    False
    """

    def plain(platform: str | None, value: str) -> str:
        return normalise_handle(
            platform, value.lower().replace("@googlemail.", "@gmail.")
        )

    wanted = plain(str(platform or "").strip().lower() or None, str(value))
    text = text.lower()
    digits = re.sub(r"[\s().+/_-]", "", wanted)
    if digits.isdecimal():  # however it is spaced, but for dates
        text = _DATE.sub(" ", text).replace("(0)", "")
        spaced = r"[\W_]{0,3}".join(digits.lstrip("0") or "0")
        if re.search(rf"(?<!\d)0*{spaced}(?!\d)", text):
            return True
        by_number = _platform(platform) in _BY_NUMBER
        return by_number and _names_number(text, str(value))
    if not wanted:
        return False
    unmarked = re.sub(r"(?<!\w)_+|_+(?!\w)", " ", text)  # _emphasis_
    if _EMAIL.fullmatch(
        wanted
    ):  # a whole email: ada@example.org is not in "x.ada@example.org"
        found = (e.strip("-.+%'") for t in (text, unmarked) for e in _EMAIL.findall(t))
        return any(wanted in (plain("email", e), plain(platform, e)) for e in found)
    named = re.compile(rf"(?<!\w)(?<!\w-){re.escape(wanted)}(?!\w|-\w)")
    return any(named.search(t) for t in (text, unmarked))


#: What an entry, or the list of them, starts with.
_ENTRY_WORDS = re.compile(
    r"\b(?:platform|identities)\b[\"']?[ \t]*:|[-{][ \t]*[\"']?value\b[\"']?[ \t]*:|<<",
    re.I,
)
#: An entry that is written elsewhere: ``- *ada``.
_ALIAS_ENTRY = re.compile(r"-[ \t]*\*[^\s,\[\]{}*]+[ \t]*$")
_COMMENT = re.compile(r"(?:^|\s)#")


def _after_lost_bytes(text: str) -> Iterator[_Doubt]:
    """The doubts about what follows a byte that was lost, on its line: the byte may have been
    the end of the line, and what follows is then read as more of a comment or a text."""
    message = "a byte was lost, and what follows it on that line may be an entry"
    for line in text.split("\n") if UNREADABLE in text else ():
        before, lost, after = line.partition(UNREADABLE)
        in_comment = _COMMENT.search(before) and _ENTRY_WORDS.search(after)
        if in_comment or _ALIAS_ENTRY.search(after):
            yield _Doubt(message)
        elif after.strip():
            yield _Doubt(message, within=(after,))


def _beside(text: str, data: dict) -> list[KeyBeside]:
    """The keys beside the entries that nobody reads: not one that says which schema of ours the file has, nor one that stands for the entries (:func:`_misspelt`)."""
    ours = str(data.get(_SCHEMA)).startswith("acquaint/")
    if not set(data) - {_ROWS, _SCHEMA} and (ours or _SCHEMA not in data):
        return []
    return [
        beside
        for beside in keys_beside(text, _ROWS)
        if not (ours and beside.key == _SCHEMA)
        and not _misspelt({beside.key: None}, (_ROWS,))
    ]


def _unread(text: str) -> list[_Doubt]:
    data, errors, odd_keys = load_yaml_audited(text)
    found = [*map(_Doubt, errors), *_after_lost_bytes(text)]
    if errors or not data:
        return found
    entries = data
    if isinstance(data, dict):
        misspelt = _misspelt(data, (_ROWS,))
        found += misspelt
        entries = data.get(_ROWS) or []
        if _ROWS not in data and not misspelt and set(data) - {_SCHEMA}:
            found.append(_Doubt(f"it has no {_ROWS!r}"))
        for beside in _beside(text, data):
            message = f"{beside.key!r} is not read; put its entries under {_ROWS!r}"
            if _holds_entries(data.get(beside.key)) and not beside.merged:
                found.append(_Doubt(message))
            elif beside.texts:
                found.append(_Doubt(message, within=beside.texts))
    if not isinstance(entries, list):
        return [*found, _Doubt(f"{_ROWS!r} should be a list")]
    not_text = any(
        isinstance(entry, dict) and not isinstance(entry.get(key, ""), str)
        for entry in entries
        for key in _DECISIVE
    )
    if odd_keys or not_text or "<<" in text:  # else it is read as it was written
        for wrong in rows_read_wrong(text, _ROWS, _DECISIVE):
            if wrong.key not in (_ROWS, "<<", *_DECISIVE):
                continue
            loses, forms = wrong.key not in ("platform", "status"), ()
            if wrong.typed is not None:
                forms = (wrong.typed, wrong.read)
                loses = loses and _bare(wrong.typed) != _bare(wrong.read)
            found.append(_Doubt(wrong.message, loses, forms))
    return found + [
        d for entry in entries for d in (*_misread(entry), *_spellings(entry))
    ]


def unseen_identities(
    store: Store, *, value: Any = None, platform: Any = None
) -> list[str]:
    """What is wrong with each file of handles that is not a record's: whoever it is about is an owner nobody sees. With the ``value`` of a handle, a file without entries counts when it names that handle."""

    def may_have_handles(path: str) -> bool:
        try:
            text = store.files[path]
        except (KeyError, OSError):  # a link to nothing, or a folder nobody may list
            return True
        data = load_yaml(text)[0]
        entries = data.get(_ROWS) if isinstance(data, dict) else data
        return bool(entries) or any(
            _counts(doubt, value=value, platform=platform) for doubt in _unread(text)
        )

    return [
        f"{path}: it is not read there (its folder is not a record, or it is not named {_IDENTITIES})"
        for path in store.unlisted(_IDENTITIES)
        if may_have_handles(path)
    ]


def covered(found: dict[str, Any], platform: Any, value: Any) -> bool:
    """Whether the level ``found`` (:func:`read_level`) was set for this handle."""
    return _handle(platform, value) in found["covers"]


def uncover(entity: Entity, platform: Any, value: Any) -> None:
    """Take a handle off the list the person's level was set for, as it is recorded (again).

    It only ever lowers what a handle reads as, so whoever records a handle may do it. A
    level that cannot be read is refused: mended later, it would cover the handle. Only a
    person has a level: the file beside any other record is read by nobody."""
    if entity.kind != _PERSON or CONTRIBUTOR_FILE not in entity:
        return
    with ledger_lock(entity, CONTRIBUTOR_FILE):
        text = entity.text(CONTRIBUTOR_FILE)
        found = read_level(text)
        if found["problem"]:
            raise AcquaintError(
                f"{entity.key}/{CONTRIBUTOR_FILE} cannot be read ({found['problem']}), so a "
                f"handle cannot be taken off it; fix it, or remove it with "
                f"acquaint trust-set {entity.slug} {UNKNOWN}"
            )
        if covered(found, platform, value):
            kept = [h for h in found["covers"] if h != _handle(platform, value)]
            entity[CONTRIBUTOR_FILE] = _HEADER + dump_yaml(
                {**load_yaml(text)[0], "covers": kept}
            )


def set_level(
    store: Store, key: str, level: str, *, today: str | None = None
) -> dict[str, Any]:
    """Write ``level`` for the person at ``key``, for the usable handles they have now;
    :data:`UNKNOWN` removes it. The operator's act: nothing calls this on its own."""
    entity = store[key]
    if entity.kind != _PERSON:
        raise AcquaintError(f"{entity.ref} is not a person; only a person has a level")
    if level not in (*LEVELS, UNKNOWN):
        raise AcquaintError(
            f"the level is one of {', '.join((*LEVELS, UNKNOWN))}; got {level!r}"
        )
    with ledger_lock(entity, CONTRIBUTOR_FILE):
        said = read_level(entity.text(CONTRIBUTOR_FILE))
        before = said["level"]
        if problems := unread_identities(entity):
            if level != UNKNOWN:
                raise AcquaintError(f"{entity.key}/{problems[0]}; fix it first")
        handles = handles_of(entity)
        if level == UNKNOWN:
            handles = []
            if CONTRIBUTOR_FILE in entity:
                del entity[CONTRIBUTOR_FILE]
        elif not handles:
            raise AcquaintError(
                f"{entity.ref} has no usable handle, so no contribution could be told to be "
                f"theirs; record one first (acquaint remember {entity.slug} "
                "'github:<login>' --kind identity --source ...)"
            )
        else:
            entity[CONTRIBUTOR_FILE] = _HEADER + dump_yaml(
                {
                    "trust": level,
                    "covers": handles,
                    "recorded": today or date.today().isoformat(),
                    "source": "operator",
                }
            )
    return {
        "id": entity.slug,
        "level": level,
        "previous": before,
        "covers": handles,
        "newly_covered": [
            {"handle": handle, "evidence": evidence_of(entity, handle)}
            for handle in handles
            if before == UNKNOWN or handle not in said["covers"]
        ],
    }
