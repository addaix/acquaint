"""The asks ledger and the statement register: what was asked or promised, and what the operator said.

Two files beside an entity's entry file, both YAML a person can read and fix:

``asks.yaml`` -- one row per request, question, offer or promise across **all** of the
entity's conversations (the digests' "Open threads" bullets cannot be closed by an answer
that arrives in another conversation; the ledger can):

.. code-block:: yaml

    asks:
    - id: a1
      kind: request                     # request, question, offer or promise
      from: me                          # "me" is the operator; anyone else by record id
      to: ada-lovelace
      ref: slack:example-org/C0EXAMPLE  # the conversation the ask was made in
      at: '2026-11-03T10:15:00+01:00'   # the message time, with its offset (the anchor of the ask)
      ask: Send the Q4 numbers before Friday
      state: open                       # open, answered, declined, withdrawn or superseded
      phase: requested                  # where the conversation for action is (see below)
      next: ada-lovelace                # who holds the next move
      respond_by: {date: '2026-11-07', basis: stated}   # optional: stated in a message, or inferred
      complete_by: {date: '2026-11-14', basis: inferred}
      thread: q4-numbers                # optional: one exchange that spans conversations
      source: correspond:d7             # optional: what opened it (a sent record, an inbound message)
      register: askafter:AA-12          # optional: filed in a register, which keeps its state
      proposed: true                    # an agent's proposal until a round confirms it
      history:                          # append-only: the row's state is its last entry
      - {state: open, anchor: '2026-11-03T10:15:00+01:00', recorded: '2026-11-04'}

``phase`` follows the request through its conversation for action (Winograd and Flores):
``requested`` → (``countered``) → ``promised`` → ``delivered`` → ``satisfied``, with the exits
``declined``, ``withdrawn``, ``reneged`` and ``lapsed``. It sits **beside** ``state``, which
every reader already knows, and each phase reads as one state (:data:`PHASE_STATE`): a
reader that knows only ``state`` keeps working. Rows written before phases existed get one
from their state with :func:`migrate_asks` (expand, then migrate; dropping ``state`` for the
phase is a later, separate step). Who holds the next move follows the phase
(:func:`whose_move`); whether the ask is overdue is computed from its dates and never stored
(:func:`ask_view`). The follow-up clock is not kept here: an openloops ``waiting`` loop per
open ask, linked by the ask's id, owns it.

Rows open from four places: a round's reading (``ask-add``), the operator's sent messages
(:func:`propose_from_sent`: an awaited reply, and the promises the message made), messages
that ask the operator for something (:func:`propose_from_inbound`, gated on a labelled
evaluation set), and a register that keeps an ask's state itself (``register``: its phase is
read from there by :func:`read_register`, never copied).

``said.yaml`` -- one row per message the operator sent: where and when, to whom, the asks
and claims it made (gists, **never the message text**), and what the message rests on (a
decision record, an issue, a report, a measurement). Withdrawing a finding starts with one
query (``said --rests-on <ref>``), not a search of every conversation.

Both keep two times: ``at`` (when it was true) and ``recorded`` (when it was written down).
A later correction is a new ``history`` or ``corrections`` entry, never a rewrite. A row
changes state only with an anchor (the message that changed it), and an agent's row is a
proposal until the round that read the message confirms it. A row a hand edit left
malformed is skipped by the listings and reported by :func:`ask_problems`; it is never
dropped from the file.

>>> row = new_ask([], sender="me", to="ada-lovelace", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send the numbers", recorded="2026-11-04")
>>> row["id"], row["next"], row["state"]
('a1', 'ada-lovelace', 'open')
"""

from __future__ import annotations

from email.utils import getaddresses
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, NoReturn

from acquaint.digests import digests
from acquaint.records import (
    blank_frontmatter,
    dump_yaml,
    load_yaml,
    sectioned_items,
)
from acquaint.store import AcquaintError, Entity

__all__ = [
    "ASKS_FILE",
    "ASK_KINDS",
    "ASK_PHASES",
    "ASK_STATES",
    "DATE_BASES",
    "DFLT_LOCK_TIMEOUT",
    "DFLT_STALE_DAYS",
    "MAX_CHARS",
    "MAX_CLAIMS",
    "MAX_WORDS",
    "OPERATOR",
    "PHASE_STATE",
    "SAID_FILE",
    "ask_problems",
    "ask_view",
    "INBOUND_SOURCE",
    "MIN_CASES",
    "MIN_PRECISION",
    "asks_from_inbound",
    "asks_from_sent",
    "cached_registers",
    "configured_registers",
    "registers_for",
    "detect_request",
    "propose_from_inbound",
    "propose_from_sent",
    "read_register",
    "request_cases",
    "score_detector",
    "read_correspond_sent",
    "confirm_ask",
    "correct_said",
    "find_row",
    "ledger_lock",
    "list_asks",
    "list_said",
    "mentions",
    "migrate_asks",
    "move_ask",
    "new_ask",
    "new_said",
    "open_threads_view",
    "phase_of",
    "project_ask",
    "project_statement",
    "read_asks",
    "read_said",
    "said_to",
    "settle_ask",
    "store_said",
    "update_rows",
    "whose_move",
    "within_audience",
    "write_asks",
    "write_said",
]

ASKS_FILE = "asks.yaml"
SAID_FILE = "said.yaml"
#: How the operator is written in ``from``, ``to``, ``next`` and ``readers`` (any case is read as this).
OPERATOR = "me"
ASK_KINDS = ("request", "question", "offer", "promise")
ASK_STATES = ("open", "answered", "declined", "withdrawn", "superseded")
#: The steps of a conversation for action, the open ones first.
ASK_PHASES = (
    "requested",
    "countered",
    "promised",
    "delivered",
    "satisfied",
    "declined",
    "withdrawn",
    "reneged",
    "lapsed",
)
#: The state each phase reads as, for a reader that knows only ``state``.
PHASE_STATE = {
    "requested": "open",
    "countered": "open",
    "promised": "open",
    "delivered": "open",
    "satisfied": "answered",
    "declined": "declined",
    "withdrawn": "withdrawn",
    "reneged": "withdrawn",
    "lapsed": "withdrawn",
}
#: Where an open phase may go next (a closed ask reopens with ``settle_ask(state="open")``).
_NEXT_PHASES = {
    "requested": (
        "countered",
        "promised",
        "delivered",
        "declined",
        "withdrawn",
        "lapsed",
    ),
    "countered": ("requested", "promised", "declined", "withdrawn", "lapsed"),
    "promised": ("delivered", "reneged", "withdrawn", "lapsed"),
    "delivered": ("satisfied", "promised", "withdrawn", "lapsed"),
}
#: The phase a state reads as when a row has none yet (``open`` depends on the kind).
_STATE_PHASE = {"answered": "satisfied", "declined": "declined", "withdrawn": "withdrawn"}
#: How a due date is known: said in a message, or inferred by whoever wrote the row.
DATE_BASES = ("stated", "inferred")
#: Who moves the ask in a ``move_ask`` without a party: a timer (a grace period ran out).
TIMER = "timer"
#: An ask or a claim is a gist, not a message: more words, characters or claims than these is refused.
MAX_WORDS = 25
MAX_CHARS = 200
MAX_CLAIMS = 10
#: ... nor all the claims of one message more than this many words together, nor its
#: readers and references more than this many, nor a reference longer than this.
MAX_ROW_WORDS = 120
MAX_READERS = 30
MAX_REFS = 10
MAX_REF_CHARS = 100
#: The longest a reference, thread name, anchor or reader may be.
_MAX_FIELD = 200
#: A row nobody re-checked for this many days is stale (see :func:`ask_problems`).
DFLT_STALE_DAYS = 14
#: Who holds the next move when an ask is opened: the one asked (a request, a question, an
#: offer, which waits on its recipient) or the one who promised.
_NEXT_OF_KIND = {"request": "to", "question": "to", "offer": "to", "promise": "from"}
_REQUIRED_ASK = ("id", "kind", "from", "to", "ref", "at", "ask", "state", "next")


def _moment(value: Any, what: str) -> datetime:
    """An ISO 8601 time **with its offset** (a naive time reads differently on each machine)."""
    text = value.isoformat() if isinstance(value, (datetime, date)) else str(value)
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise AcquaintError(
            f"{what} must be an ISO 8601 time with its offset, e.g. 2026-11-03T10:15:00+01:00, not {text!r}"
        )
    return moment


def _iso(value: Any, what: str) -> str:
    _moment(value, what)
    return value.isoformat() if isinstance(value, datetime) else str(value).strip()


def _short(value: Any, what: str, *, limit: int = _MAX_FIELD) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise AcquaintError(f"{what} is empty")
    if len(text) > limit:
        raise AcquaintError(f"{what} is {len(text)} characters: {limit} at most")
    return text


def _party(value: Any, what: str) -> str:
    text = _short(value, what)
    return OPERATOR if text.lower() == OPERATOR else text


def _words(text: str) -> int:
    """Words as a reader counts them: invisible characters (zero-width spaces and joiners) separate, accents and compatibility forms fold."""
    import unicodedata

    plain = "".join(
        " " if unicodedata.category(c) == "Cf" else c
        for c in unicodedata.normalize("NFKC", text)
    )
    return len(re.findall(r"\w+", plain))


def _gist(value: Any, what: str) -> str:
    text = _short(value, what, limit=MAX_CHARS)
    if _words(text) > MAX_WORDS:
        raise AcquaintError(
            f"{what} is {_words(text)} words: say it in {MAX_WORDS} or fewer "
            "(the register holds gists, never message text; POLICY.md)"
        )
    return text


def _anchor(value: Any) -> str:
    if not " ".join(str(value or "").split()):
        raise AcquaintError(
            "an anchor is needed: the time (ISO 8601) or the permalink of the message that shows it"
        )
    return _short(value, "the anchor")


def _today(today: str | None) -> str:
    return today or date.today().isoformat()


def _due(value: Any, what: str) -> dict | None:
    """A due date as stored: ``{date, basis}``. ``value`` is a date (``2026-11-07``) or a time
    with its offset, said in a message (``stated``, the default), or a mapping with ``date``
    and ``basis`` (``stated`` or ``inferred``)."""
    if value is None or value == "":
        return None
    basis = "stated"
    if isinstance(value, Mapping):
        basis = value.get("basis", "stated")
        value = value.get("date")
    if basis not in DATE_BASES:
        raise AcquaintError(f"{what}: basis is {' or '.join(DATE_BASES)}, not {basis!r}")
    text = (
        value.isoformat() if isinstance(value, (datetime, date)) else str(value).strip()
    )
    if "T" in text:
        text = _iso(text, what)
    else:
        try:
            text = date.fromisoformat(text).isoformat()
        except ValueError:
            raise AcquaintError(
                f"{what} must be a date (2026-11-07) or an ISO 8601 time with its offset, not {text!r}"
            ) from None
    return {"date": text, "basis": basis}


def _past(due: Any, now: datetime) -> bool:
    """Has the due date (stored or as written) gone by at ``now``? A date alone runs to the end of its day."""
    try:
        due = _due(due, "a due date") or {}
    except AcquaintError:
        return False
    text = str(due.get("date", ""))
    if "T" in text:
        return _moment(text, "a due date") < now
    try:
        return date.fromisoformat(text) < now.date()
    except ValueError:
        return False


# ------------------------------------------------------------------------- storage


def _read(entity: Entity, file: str, key: str) -> list[dict]:
    if file not in entity:
        return []
    data, errors = load_yaml(entity[file])
    if errors:
        raise AcquaintError(f"{entity.key}/{file}: {'; '.join(errors)}")
    rows = data.get(key) if isinstance(data, Mapping) else None
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise AcquaintError(f"{entity.key}/{file}: '{key}' should be a list of mappings")
    return rows


def read_asks(entity: Entity) -> list[dict]:
    """Every row of the entity's ``asks.yaml``, malformed ones included (empty when the file is missing); raises on a file that does not parse."""
    return _read(entity, ASKS_FILE, "asks")


def read_said(entity: Entity) -> list[dict]:
    """Every row of the entity's ``said.yaml``, malformed ones included; raises on a file that does not parse."""
    return _read(entity, SAID_FILE, "said")


#: How long a writer waits for the file's lock (a write takes milliseconds).
DFLT_LOCK_TIMEOUT = 10.0
_process_locks: dict[tuple, threading.Lock] = {}
_process_locks_guard = threading.Lock()


@contextmanager
def ledger_lock(
    entity: Entity,
    file: str,
    *,
    timeout: float = DFLT_LOCK_TIMEOUT,
    stale: float | None = None,
) -> Iterator[None]:
    """Hold the exclusive right to change ``file`` (``asks.yaml``, ``said.yaml``) of ``entity``.

    On disk: an operating-system lock (``flock``, ``msvcrt.locking`` on Windows) on a
    hidden file beside the data (``.<file>.lock``), retried for ``timeout`` seconds. The
    system drops it when its holder ends, whatever the way, so no lock is ever stale and
    none is ever broken from under a live writer (``stale`` is ignored: kept so callers of
    the first version still work). In memory (a ``dict`` store): a process lock. Read,
    change and write the file inside it, or two writers can pick the same id or lose
    each other's row (see :func:`update_rows`).
    """
    store = entity.store
    if store.root is None:
        with _process_locks_guard:
            lock = _process_locks.setdefault(
                (id(store.files), entity.key, file), threading.Lock()
            )
        if not lock.acquire(timeout=timeout):
            raise AcquaintError(
                f"{entity.key}/{file} is being written by someone else (waited {timeout:g}s)"
            )
        try:
            yield
        finally:
            lock.release()
        return
    path = store.root / entity.key / f".{file}.lock"
    fd = os.open(
        path, os.O_CREAT | os.O_RDWR
    )  # a persistent file: the lock is on it, not its existence
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _lock_fd(fd)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise AcquaintError(
                        f"{entity.key}/{file} is being written by someone else (waited {timeout:g}s)"
                    ) from None
                time.sleep(0.005)
        try:
            yield
        finally:
            _unlock_fd(fd)
    finally:
        os.close(fd)


def _lock_fd(fd: int) -> None:
    """Take the exclusive advisory lock on an open file, without blocking (``OSError`` when held)."""
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:  # Windows
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)


def _unlock_fd(fd: int) -> None:
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
    except ImportError:  # Windows
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def _write_text(entity: Entity, file: str, text: str) -> None:
    """Write a file whole: on disk through a temporary file and a rename, so a reader never sees half of it."""
    store = entity.store
    if store.root is None:
        entity[file] = text
        return
    path = store.root / entity.key / file
    temporary = path.with_name(f".{file}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    finally:  # a failed rename (a file held open on Windows) must not leave the copy behind
        if temporary.exists():
            temporary.unlink()


def write_asks(entity: Entity, rows: Sequence[dict]) -> None:
    _write_text(entity, ASKS_FILE, dump_yaml({"asks": list(rows)}))


def write_said(entity: Entity, rows: Sequence[dict]) -> None:
    _write_text(entity, SAID_FILE, dump_yaml({"said": list(rows)}))


def update_rows(
    entity: Entity, file: str, change: Callable[[list[dict]], tuple[list[dict], Any]]
) -> Any:
    """Change ``file`` (``asks.yaml`` or ``said.yaml``) of ``entity`` safely against other writers.

    Under :func:`ledger_lock`, the rows are read, ``change(rows)`` returns ``(new_rows,
    result)`` (pick ids from ``rows`` inside it: they are current), the rows are written
    whole, and ``result`` is returned. Nothing is written when ``change`` raises.
    """
    reader, writer = (
        (read_asks, write_asks) if file == ASKS_FILE else (read_said, write_said)
    )
    with ledger_lock(entity, file):
        rows = reader(entity)
        new_rows, result = change(rows)
        writer(entity, new_rows)
    return result


def _next_id(rows: Sequence[dict], prefix: str) -> str:
    used = [
        int(str(r["id"])[len(prefix) :])
        for r in rows
        if str(r.get("id", "")).startswith(prefix)
        and str(r["id"])[len(prefix) :].isdigit()
    ]
    return f"{prefix}{max(used, default=0) + 1}"


def find_row(rows: Sequence[dict], row_id: str, what: str = "row") -> dict:
    """The row called ``row_id`` (ids compare as text); raises, listing the ids, when there is none."""
    for row in rows:
        if str(row.get("id")) == str(row_id):
            return row
    raise AcquaintError(
        f"no {what} {row_id!r}: ids are {', '.join(str(r.get('id')) for r in rows) or '(none yet)'}"
    )


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(v, str) and v.strip() for v in value
    )


def _ask_shape(row: Mapping) -> str | None:
    """Why this ask row cannot be read, or ``None``."""
    lacking = [
        k for k in _REQUIRED_ASK if not (isinstance(row.get(k), str) and row[k].strip())
    ]
    if lacking:
        return f"{row.get('id', '?')}: {', '.join(lacking)} missing or not text"
    history = row.get("history", [])
    if not isinstance(history, list) or not all(isinstance(h, Mapping) for h in history):
        return f"{row['id']}: history must be a list of mappings"
    try:
        _moment(row["at"], "at")
        for name in ("respond_by", "complete_by"):
            if row.get(name) is not None and _due(row[name], name) is None:
                raise AcquaintError(f"{name} must be a date or {{date, basis}}")
    except AcquaintError as error:
        return f"{row['id']}: {error}"
    return None


def _said_shape(row: Mapping) -> str | None:
    lacking = [
        k
        for k in ("id", "ref", "at")
        if not (isinstance(row.get(k), str) and row[k].strip())
    ]
    if (
        lacking
        or not row.get("readers")
        or not _texts(row.get("readers"))
        or not _texts(row.get("claims"))
    ):
        return f"{row.get('id', '?')}: id, ref and at must be text, readers and claims lists of text"
    if "rests_on" in row and not _texts(row["rests_on"]) and row["rests_on"] != []:
        return f"{row['id']}: rests_on must be a list of text"
    try:
        _moment(row["at"], "at")
    except AcquaintError as error:
        return f"{row['id']}: {error}"
    return None


# ---------------------------------------------------------------------------- asks


def new_ask(
    rows: Sequence[dict],
    *,
    sender: str,
    to: str,
    ref: str,
    at: str,
    ask: str,
    kind: str = "request",
    next_move: str | None = None,
    thread: str | None = None,
    proposed: bool = False,
    recorded: str | None = None,
    phase: str | None = None,
    respond_by: Any = None,
    complete_by: Any = None,
    source: str | None = None,
    register: str | None = None,
) -> dict:
    """The new open row for an ask made at ``at`` in conversation ``ref`` (it is not added to ``rows``).

    ``kind`` decides who holds the next move: the one asked (request, question, offer) or
    the one who promised; ``next_move`` overrides it. ``proposed`` marks an agent's row.
    ``phase`` is where it starts (``requested``, or ``promised`` for a promise; an open phase
    only); ``respond_by`` and ``complete_by`` are the dates a message stated (or a mapping
    ``{date, basis: inferred}``); ``source`` names what opened the row (a correspond outbound
    record, say), so the same source never opens it twice. ``register`` (``<name>:<code>``)
    says the ask was filed in a register that keeps its state: the row is then never
    settled or moved here, and its phase is read from the register (:func:`read_register`).
    """
    if kind not in ASK_KINDS:
        raise AcquaintError(f"kind must be one of {', '.join(ASK_KINDS)}; got {kind!r}")
    phase = phase or ("promised" if kind == "promise" else "requested")
    if phase not in _NEXT_PHASES:
        raise AcquaintError(
            f"an ask starts in an open phase ({', '.join(_NEXT_PHASES)}), not {phase!r}"
        )
    sender, to = _party(sender, "from"), _party(to, "to")
    holder = (
        _party(next_move, "next")
        if next_move
        else whose_move(
            {"kind": kind, "from": sender, "to": to, "phase": phase, "state": "open"}
        )
    )
    at = _iso(at, "at")
    row: dict[str, Any] = {
        "id": _next_id(rows, "a"),
        "kind": kind,
        "from": sender,
        "to": to,
        "ref": _short(ref, "ref"),
        "at": at,
        "ask": _gist(ask, "the ask"),
        "state": "open",
        "phase": phase,
        "next": holder,
    }
    for name, value in (("respond_by", respond_by), ("complete_by", complete_by)):
        if (due := _due(value, name)) is not None:
            row[name] = due
    if thread:
        row["thread"] = _short(thread, "thread")
    if source:
        row["source"] = _short(source, "source")
    if register:
        row["register"] = _register(register)
    if proposed:
        row["proposed"] = True
    row["history"] = [
        {"state": "open", "phase": phase, "anchor": at, "recorded": _today(recorded)}
    ]
    return row


def settle_ask(
    row: dict,
    *,
    state: str,
    anchor: str,
    rows: Sequence[dict] = (),
    next_move: str | None = None,
    note: str | None = None,
    replaced_by: str | None = None,
    recorded: str | None = None,
) -> dict:
    """Change a row's state and keep the old one in ``history``. ``open`` again is a re-check (or a reopening).

    Refused: no ``anchor`` (the message that shows the change); a row that is still a
    proposal, except to reject it (``withdrawn``: the row stays, so whatever proposed it
    does not propose it again); ``superseded`` without ``replaced_by``, the id of another row of ``rows``
    (and ``replaced_by`` with any other state). A row reopened waits on whoever its kind
    says (``next_move`` overrides). The ask's own text and times never change.
    """
    if state not in ASK_STATES:
        raise AcquaintError(
            f"state must be one of {', '.join(ASK_STATES)}; got {state!r}"
        )
    if row.get("proposed") and state != "withdrawn":
        raise AcquaintError(
            f"{row.get('id')} is a proposal: confirm it (confirm_ask) after reading its message, then settle it"
            " (or reject it: state withdrawn)"
        )
    if row.get("register") and not row.get("proposed"):
        raise AcquaintError(_kept_elsewhere(row))
    entry: dict[str, Any] = {
        "state": state,
        "anchor": _anchor(anchor),
        "recorded": _today(recorded),
    }
    if state == "superseded":
        if not replaced_by:
            raise AcquaintError(
                "superseded needs replaced_by: the id of the row that replaces it"
            )
        if str(replaced_by) == str(row.get("id")):
            raise AcquaintError("a row cannot replace itself")
        find_row(rows, replaced_by, "row")
        entry["replaced_by"] = str(replaced_by)
    elif replaced_by:
        raise AcquaintError("replaced_by goes with state superseded only")
    if note:
        entry["note"] = _gist(note, "the note")
    if next_move:
        holder = _party(next_move, "next")
    elif state == "open":
        holder = (
            (
                row["from"]
                if _NEXT_OF_KIND.get(row.get("kind"), "to") == "from"
                else row["to"]
            )
            if row.get("state") != "open"
            else row.get("next")
        )
    else:
        holder = "nobody"
    if "phase" in row and state != "superseded":  # a row with a phase keeps it in step
        if state != "open":
            entry["phase"] = row["phase"] = _STATE_PHASE[state]
        elif row["phase"] not in _NEXT_PHASES:  # reopened: back to where its kind starts
            entry["phase"] = row["phase"] = (
                "promised" if row.get("kind") == "promise" else "requested"
            )
        if state == "open" and not next_move and row.get("state") != "open":
            # reopened: the next move follows the phase (a re-check keeps a hand-set one)
            holder = whose_move({**row, "state": "open"})
    row["state"] = state
    row["next"] = holder
    row.setdefault("history", []).append(entry)
    return row


def _kept_elsewhere(row: Mapping) -> str:
    return (
        f"{row.get('id')} is kept in the register {row['register']}: its state is read from there"
        " (asks shows it), never changed here"
    )


def _customer(row: Mapping) -> str:
    """Who the ask serves: the one who asked (a request, a question), or the one offered or promised to."""
    return row["from"] if row.get("kind") in ("request", "question") else row["to"]


def _performer(row: Mapping) -> str:
    return row["to"] if _customer(row) == row["from"] else row["from"]


def phase_of(row: Mapping) -> str | None:
    """The row's phase: its own, or the one its state reads as (``None`` for a superseded row).

    While rows written by readers that know only ``state`` are about, ``state`` wins: a
    phase that reads as another state (the row was settled by an older version, or by
    hand) gives way to the one its state reads as.
    """
    if row.get("state") == "superseded":
        return None
    if row.get("phase") in ASK_PHASES and PHASE_STATE[row["phase"]] == row.get("state"):
        return row["phase"]
    if row.get("state") == "open":
        return "promised" if row.get("kind") == "promise" else "requested"
    return _STATE_PHASE.get(row.get("state"))


def whose_move(row: Mapping) -> str:
    """Who holds the next move, from the phase: the one asked (``requested``), the asker
    (``countered``), the performer (``promised``), the customer (``delivered``, to declare
    it satisfied), or ``nobody`` once it ended.

    >>> row = {"kind": "request", "from": "me", "to": "ada-lovelace", "state": "open", "phase": "delivered"}
    >>> whose_move(row), whose_move({**row, "phase": "promised"})
    ('me', 'ada-lovelace')
    """
    phase = phase_of(row)
    if phase == "requested":
        return row["to"]
    if phase == "countered":
        return row["from"]
    if phase == "promised":
        return _performer(row)
    if phase == "delivered":
        return _customer(row)
    return "nobody"


def move_ask(
    row: dict,
    *,
    phase: str,
    anchor: str,
    by: str,
    note: str | None = None,
    recorded: str | None = None,
) -> dict:
    """Move a row to its next ``phase``, with the ``anchor`` of the message (or the moment)
    that moved it and who moved it (``by``: a party, ``me`` for the operator, or ``timer``).

    Refused: a proposal; a superseded row; a step the conversation does not take (a closed
    ask reopens with ``settle_ask(state="open")``); ``withdrawn`` or ``lapsed`` by anyone but
    the operator (only the operator ends an ask unsatisfied); ``satisfied`` by anyone but the
    one the ask serves, except a question a ``timer`` closes after its grace period (undone by
    reopening it). ``state`` and ``next`` follow the phase; the old ones stay in ``history``.
    """
    if row.get("proposed"):
        raise AcquaintError(
            f"{row.get('id')} is a proposal: confirm it (confirm_ask) after reading its message, then move it"
        )
    if row.get("state") == "superseded":
        raise AcquaintError(
            f"{row.get('id')} is superseded: move the row that replaced it"
        )
    if row.get("register"):
        raise AcquaintError(_kept_elsewhere(row))
    if "phase" in row and row["phase"] != phase_of(row):
        raise AcquaintError(
            f"{row.get('id')} is {row.get('state')} but its phase says {row.get('phase')}: "
            "settle it again (ask-settle) before moving it"
        )
    current = phase_of(row)
    if phase not in ASK_PHASES:
        raise AcquaintError(
            f"phase must be one of {', '.join(ASK_PHASES)}; got {phase!r}"
        )
    if phase not in _NEXT_PHASES.get(current, ()):
        steps = _NEXT_PHASES.get(current)
        raise AcquaintError(
            f"{row.get('id')} is {current}: it moves to {', '.join(steps)}, not {phase}"
            if steps
            else f"{row.get('id')} has ended ({current}): reopen it with state open first"
        )
    mover = TIMER if str(by).strip().lower() == TIMER else _party(by, "by")
    same = lambda a, b: a.casefold() == str(b).casefold()  # noqa: E731
    if phase in ("withdrawn", "lapsed") and mover != OPERATOR:
        raise AcquaintError(
            f"only the operator ({OPERATOR}) ends an ask {phase}, not {mover}"
        )
    if phase == "declined" and not same(mover, row["to"]):
        raise AcquaintError(f"only {row['to']}, who was asked, declines it")
    if phase == "reneged" and not same(mover, _performer(row)):
        raise AcquaintError(f"only {_performer(row)}, who promised, reneges")
    if phase == "satisfied" and not same(mover, _customer(row)):
        if not (mover == TIMER and row.get("kind") == "question"):
            raise AcquaintError(
                f"only {_customer(row)}, whom the ask serves, declares it satisfied"
                " (a timer may close a question after its grace period)"
            )
    elif mover == TIMER and phase != "satisfied":
        raise AcquaintError("a timer only closes a question after its grace period")
    entry: dict[str, Any] = {
        "state": PHASE_STATE[phase],
        "phase": phase,
        "anchor": _anchor(anchor),
        "by": mover,
        "recorded": _today(recorded),
    }
    if note:
        entry["note"] = _gist(note, "the note")
    row["phase"] = phase
    row["state"] = PHASE_STATE[phase]
    row["next"] = whose_move(row)
    row.setdefault("history", []).append(entry)
    return row


def ask_view(
    row: Mapping,
    *,
    now: datetime | str | None = None,
    registers: Mapping[str, Callable[[str], Any]] | None = None,
) -> dict:
    """What is computed about a row and never stored: its phase, whose move it is, and
    which date it is past (``overdue``: ``respond_by`` while nobody answered, ``complete_by``
    until it is delivered; ``None`` when neither).

    A row kept in a register takes its phase from there (``registers``, see
    :func:`read_register`), and the view says what the register said under ``register``;
    one nobody can read has phase ``None``, move ``unknown`` and no ``overdue``.

    >>> row = new_ask([], sender="me", to="ada", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send it", respond_by="2026-11-05")
    >>> ask_view(row, now="2026-11-06T09:00:00+01:00")["overdue"]
    'respond_by'
    """
    moment = _moment(now, "now") if now is not None else datetime.now().astimezone()
    kept = read_register(row, registers) if row.get("register") else None
    if kept is not None:
        if kept["phase"] is None:
            return {"phase": None, "move": "unknown", "overdue": None, "register": kept}
        row = {**row, "phase": kept["phase"], "state": PHASE_STATE[kept["phase"]]}
    phase = phase_of(row)
    overdue = None
    if phase in ("requested", "countered") and row.get("respond_by") is not None:
        if _past(row["respond_by"], moment):
            overdue = "respond_by"
    if overdue is None and phase in ("requested", "countered", "promised"):
        if row.get("complete_by") is not None and _past(row["complete_by"], moment):
            overdue = "complete_by"
    view = {
        "phase": phase,
        "move": whose_move(row) if phase else "nobody",
        "overdue": overdue,
    }
    if kept is not None:
        view["register"] = kept
    return view


def migrate_asks(rows: Sequence[dict]) -> int:
    """Give every well-formed row without a phase the one its state reads as; how many changed.

    The expand step: readers that know only ``state`` are untouched (the phase sits beside
    it). A superseded row keeps no phase.
    """
    changed = 0
    for row in rows:
        if _ask_shape(row) or "phase" in row:
            continue
        if (phase := phase_of(row)) is not None:
            row["phase"] = phase
            changed += 1
    return changed


def confirm_ask(row: dict, *, anchor: str, recorded: str | None = None) -> dict:
    """Turn an agent's proposed row into a confirmed one; ``anchor`` is the message the round read."""
    if not row.get("proposed"):
        raise AcquaintError(f"{row.get('id')} is not a proposal")
    if row.get("state") != "open":
        raise AcquaintError(
            f"{row.get('id')} was rejected ({row.get('state')}): it stays a record of that"
        )
    del row["proposed"]
    row.setdefault("history", []).append(
        {
            "state": row.get("state", "open"),
            "anchor": _anchor(anchor),
            "recorded": _today(recorded),
            "note": "confirmed",
        }
    )
    return row


def list_asks(
    rows: Sequence[dict],
    *,
    on: str | None = None,
    open_only: bool = False,
    ref: str | None = None,
    thread: str | None = None,
    registers: Mapping[str, Callable[[str], Any]] | None = None,
) -> list[dict]:
    """The well-formed rows, oldest ask first (by time, not by text); ``on="me"`` keeps the open ones waiting on the operator, ``on="them"`` the open ones waiting on someone else.

    ``open_only`` hides settled rows; ``ref`` or ``thread`` narrows to one conversation or exchange.
    A row kept in a register is open, and waits on whoever its phase gives the move to,
    as its register says (``registers``, :func:`read_register`, each code read once per
    listing), and the listed copy's ``next`` says so; with no reader for it, it is listed
    as stored.
    """
    if on not in (None, "me", "them"):
        raise AcquaintError(f"on must be 'me' or 'them'; got {on!r}")
    registers = cached_registers(registers)
    chosen = []
    for row in rows:
        if _ask_shape(row):
            continue
        is_open, nxt = row["state"] == "open", row["next"]
        if row.get("register") and registers and (open_only or on):
            kept = read_register(row, registers)
            if kept["phase"] is not None:  # the register's phase, and whose move it gives
                is_open = PHASE_STATE[kept["phase"]] == "open"
                nxt = whose_move(
                    {**row, "phase": kept["phase"], "state": PHASE_STATE[kept["phase"]]}
                )
        if (open_only or on) and not is_open:
            continue
        if nxt != row["next"]:
            row = {**row, "next": nxt}
        if on == "me" and nxt != OPERATOR:
            continue
        if on == "them" and nxt in (OPERATOR, "nobody"):
            continue
        if ref and row["ref"] != ref:
            continue
        if thread and row.get("thread") != thread:
            continue
        chosen.append(row)
    return sorted(chosen, key=lambda r: _moment(r["at"], "at"))


# ------------------------------------------------------------- rows from sent messages

#: What a row opened from a correspond outbound record names as its ``source``.
SENT_SOURCE = "correspond:"


def read_correspond_sent(since: str | None = None) -> list[dict]:
    """The default reader for :func:`propose_from_sent`: correspond's outbound records that
    were sent (``correspond drafts --state sent``); :func:`asks_from_sent` keeps those that
    expect a reply or carry promises."""
    try:
        from correspond import tools as correspond_tools
    except ImportError as error:
        raise AcquaintError(
            f"reading sent messages needs correspond installed ({error})"
        ) from None
    drafts = getattr(correspond_tools, "drafts", None)
    if drafts is None:
        raise AcquaintError(
            "this correspond keeps no outbound records yet (its draft verb, addaix/correspond#176): update correspond"
        )
    found = drafts(state="sent", since=since)
    if found.get("ok") is False:
        raise AcquaintError(
            f"correspond could not list its sent records: {found.get('summary') or found.get('error')}"
        )
    return list(found.get("drafts") or [])


def _shortened(text: Any) -> str:
    """``text`` cut to a gist's size (:data:`MAX_WORDS` words as a gist counts them, :data:`MAX_CHARS` characters)."""
    whole = " ".join(str(text or "").split())
    out = whole[: MAX_CHARS - 1]
    while out and _words(out) > MAX_WORDS:  # each pass is shorter: it ends
        cut = out.rsplit(" ", 1)[0]
        out = cut if len(cut) < len(out) else out[:-1]
    return out.rstrip() + ("…" if out != whole else "")


def asks_from_sent(
    records: Iterable[Mapping], *, resolve: Callable[[str], str | None]
) -> tuple[list[tuple[str, dict]], list[str]]:
    """``(proposals, unresolved)`` for correspond's sent records that expect a reply.

    One proposal per recipient ``resolve`` links to a record (``resolve(handle)`` is its id,
    or ``None``): the record's id and the keywords of :func:`new_ask` for a ``request`` from
    the operator, waiting on that person, anchored at the send, its ``source`` the outbound
    record. correspond knows no people: the link from a handle to a person is made here, and
    a handle nobody owns is returned in ``unresolved`` rather than guessed.

    A record's ``promises`` (``[{"gist", "complete_by"}]``: what the operator promised in the
    message, as correspond's outbound rulebook found it) open one ``promise`` row each, from
    the operator to each recipient, its ``complete_by`` inferred from the message, its
    ``source`` ``correspond:<id>/promise<n>``; they need no ``expects_reply``.
    """
    proposals: list[tuple[str, dict]] = []
    unresolved: list[str] = []
    for record in records:
        if record.get("state", "sent") != "sent":
            continue
        promises = [
            p
            for p in record.get("promises") or ()
            if isinstance(p, Mapping) and p.get("gist")
        ]
        if not (record.get("expects_reply") or promises):
            continue
        sent = record.get("sent") if isinstance(record.get("sent"), Mapping) else {}
        at = sent.get("at") or record.get("state_at")
        if not (record.get("id") and record.get("ref") and at):
            continue
        rows: list[dict] = []
        if record.get("expects_reply"):
            gist = _shortened(record.get("intent") or record.get("subject")) or "a reply"
            rows.append(
                {"ask": gist, "kind": "request", "source": f"{SENT_SOURCE}{record['id']}"}
            )
        for n, promise in enumerate(promises, 1):
            due = promise.get("complete_by")
            rows.append(
                {
                    "ask": _shortened(promise["gist"]),
                    "kind": "promise",
                    "source": f"{SENT_SOURCE}{record['id']}/promise{n}",
                    **(
                        {
                            # a date from a sent record was read off the text: inferred unless it says otherwise
                            "complete_by": {
                                "basis": promise.get("basis") or "inferred",
                                **due,
                            }
                            if isinstance(due, Mapping)
                            else {
                                "date": due,
                                "basis": promise.get("basis") or "inferred",
                            }
                        }
                        if due
                        else {}
                    ),
                }
            )
        recipients = record.get("recipients") or []
        for handle in [recipients] if isinstance(recipients, str) else recipients:
            entity = resolve(str(handle))
            if entity is None:
                unresolved.append(str(handle))
                continue
            for fields in rows:
                proposals.append(
                    (
                        entity,
                        {
                            "sender": OPERATOR,
                            "to": entity.rsplit("/", 1)[-1],
                            "ref": str(record["ref"]),
                            "at": str(at),
                            "proposed": True,
                            **fields,
                        },
                    )
                )
    return proposals, sorted(set(unresolved))


def propose_from_sent(
    store: Any,
    *,
    resolve: Callable[[str], str | None],
    read: Callable[..., list[dict]] | None = None,
    since: str | None = None,
    write: bool = False,
) -> dict:
    """Open a proposed ``request`` row (an awaited reply) for each sent message that expects
    one, on the record of each recipient: :func:`asks_from_sent` over ``read(since=since)``
    (correspond's records by default). A row whose source already opened one is not opened
    again. Nothing is written unless ``write``; the result lists what was (or would be) added.
    """
    records = (read or read_correspond_sent)(since=since)
    proposals, unresolved = asks_from_sent(records, resolve=resolve)
    skipped: list[str] = [  # a chat or an issue names no recipients: nobody to wait on
        f"{SENT_SOURCE}{r.get('id')}: no named recipients"
        for r in records
        if not r.get("recipients") and (r.get("expects_reply") or r.get("promises"))
    ]
    added = _open_proposals(store, proposals, skipped=skipped, write=write)
    return {
        "records": len(records),
        "added": added,
        "unresolved": unresolved,
        "skipped": skipped,
    }


def open_threads_view(
    rows: Sequence[dict],
    ref: str,
    *,
    registers: Mapping[str, Callable[[str], Any]] | None = None,
) -> list[str]:
    """The ledger as a digest's "Open threads" lines for one conversation: each open row, anchored
    (a row kept in a register is open, and waits on whom, as its register says).

    >>> row = new_ask([], sender="me", to="ada-lovelace", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send the numbers")
    >>> open_threads_view([row], "slack:x")
    ['- Send the numbers: waiting on ada-lovelace [at: 2026-11-03T10:15:00+01:00] (a1)']
    """
    registers = cached_registers(registers)
    lines = []
    for r in list_asks(rows, open_only=True, ref=ref, registers=registers):
        lines.append(f"- {r['ask']}: waiting on {r['next']} [at: {r['at']}] ({r['id']})")
    return lines


# -------------------------------------------------- rows from inbound requests (#127)

#: What a row opened from a message someone sent the operator names as its ``source``.
INBOUND_SOURCE = "correspond-in:"
#: The shipped labelled cases (``acquaint/data/asks/requests-eval.yaml``) that gate request detection.
REQUEST_CASES = "asks/requests-eval.yaml"
#: The precision a detector must reach on the cases before it writes a row.
MIN_PRECISION = 0.9
#: The fewest labelled cases a precision is believed on.
MIN_CASES = 30
#: The fewest requests a detector must find in them: one that finds almost nothing is precise and useless.
MIN_FOUND = 10
#: Conversation kinds (correspond's ``ConversationRef.kind``) shared by many people: a request there is
#: rarely to the operator, so it opens no row.
SHARED_KINDS = frozenset(
    {"group", "topic", "issue", "pull_request", "discussion", "repository", "workspace"}
)
#: Kinds that may be a shared space or a direct message (correspond calls a Slack or Discord DM a
#: ``channel`` too, a thread may sit under either, a ``chat`` may be one person or a group): a request there opens no row, and is listed in ``skipped`` so it is seen.
UNSURE_KINDS = frozenset(
    {"channel", "chat", "thread"}
)  # ``chat``: a WhatsApp or Telegram chat, one person or a group

_REQUEST_PATTERNS = re.compile(
    r"""(?ix)
    \b(?:can|could|would|will)\s+(?:you|we)\b
    | ^\s*please\s+\w+
    | \b(?:I\s+need\s+you\s+to|I'?d\s+like\s+you\s+to|would\s+you\s+mind|do\s+you\s+mind)\b
    | \bI'?d\s+appreciate\s+it\s+if\s+you\b
    | \b(?:pourriez|pourrais|pouvez|peux)[-\s](?:vous|tu)\b
    | ^\s*merci\s+(?:de|d['’])\s*(?:bien\s+vouloir\s+)?(?:(?:me|te|nous|vous|lui|leur|les|le|la|en|y)\s+|[mtl]['’]|en\s+)*
        (?!(?:votre|vos|ta|ton|tes|ce|cette|ces|rien|tout|avoir|être|été|etre
            |offre|lettre|livre|titre|ordre|centre|chambre|membre|arbre|maître|mètre|théâtre|siècle
            |dîner|déjeuner|papier|dossier|courrier|cahier|panier|atelier|escalier|quartier|calendrier|premier|dernier|fer|hiver
            |plaisir|désir|avenir|souvenir|loisir|soir|miroir|hier)\b)
        (?!\w*(?:ère|eure|(?<!b)(?<!cr)oire|(?<!f)(?<!pl)(?<!t)(?<!tr)aire)\b)\w+(?:er|ir|re)\b
    | \bvous\s+serait-il\s+possible\b
    """
)
_NOT_A_REQUEST = re.compile(
    r"""(?ix)
    \bplease\s+(?:find|note|see|ignore|disregard|excuse|forgive|accept\s+my|don'?t\s+hesitate|feel\s+free
        |do\s+not\s+reply(?![-\s]all)|don'?t\s+reply(?![-\s]all)|click|follow\s+the\s+link|unsubscribe|consider\s+the\s+environment)\b
    | \b(?:asked|said|wrote|writes|asks)\s*:\s*
    | \bwill\s+we\b
    | \blet\s+(?:me|us)\s+know\s+if\s+you\s+(?:have\s+any\s+questions|need\s+anything)\b
    | \bplease\s+(?:be\s+advised|be\s+aware|enjoy|have\s+a|stay\s+safe|take\s+care)\b
    | \b(?:said|says|asked|asks)\s+(?:if\s+|whether\s+)?(?:can|could|would|will)\s+you\b
    | \b(?:can|could|would)\s+you\s+(?:believe|imagine|look\s+at\s+that|have\s+guessed)\b
    | \bif\s+you\s+can(?:'?t|not)?\b(?!.*\?)
    | \b(?:asked|wondered)\s+\w+\s+(?:whether|if)\b
    | \bcould\s+you\s+not\s+have\b
    """
)
#: A message a program sent on someone's behalf (an absence notice): it asks nothing of the reader.
_AUTOMATED = re.compile(
    r"(?i)\b(?:out\s+of\s+(?:the\s+)?office|automatic\s+reply|auto-?reply|réponse\s+automatique"
    r"|absente?\s+du\s+bureau|do\s+not\s+reply\s+to\s+this"
    r"|OOO|(?:limited|no)\s+access\s+to\s+(?:my\s+)?e-?mails?|je\s+serai\s+absente?"
    r"|(?:am|['’]m|is|are|will\s+be|currently)\s+(?:on|away\s+on)\s+(?:vacation|holidays?|leave|annual\s+leave|parental\s+leave|sabbatical)"
    r"|(?:currently\s+)?away\s+from\s+(?:my|the)\s+(?:desk|office|email|inbox)"
    r"|en\s+(?:congés?|vacances)|je\s+suis\s+absente?)\b"
)
#: Words before an absence word that make it the topic of a greeting line ("Dear Ada, re the out of office rota"), not an absence notice.
_ABOUT = re.compile(
    r"(?i)\b(?:re|regarding|about|concerning|for|pour|concernant|au\s+sujet\s+d[eu]'?)\s*:?\s*"
    r"(?:the|your|our|my|la|le|les|l['’]|du|des)?\s*$"
)
#: A greeting or a thank-you for writing: what an absence notice may open with.
_GREETING = re.compile(
    r"(?i)^(?:(?:hi|hello|dear|hey|greetings|good\s+(?:morning|afternoon|evening)|bonjour|bonsoir|salut|cher|chère)\b[^.!?]{0,40}[,!.]?"
    r"|(?:thank\s+you|thanks|merci)\s+(?:for|pour|de)\s+(?:your|votre|ton)\s+(?:e-?mail|message|mail|courriel|note)\b.*"
    r"|thank\s+you\s+for\s+(?:reaching\s+out|contacting\s+(?:me|us)|getting\s+in\s+touch|writing)\b.*)$"
)
_QUESTION_ONLY = re.compile(r"(?i)^\s*(?:will|would|could|can)\s+you\b.*\?\s*$")
_SENTENCES = re.compile(r"(?<=[.!?;])\s+|\n+")
_WROTE = re.compile(
    r"(?im)^\s*(?:on\s.+(?:\n.*)?\bwrote:|le\s.+(?:\n.*)?\ba\s+écrit\s*:"
    r"|-{2,}\s*(?:original message|message d['’]origine|forwarded message|message transféré)"
    r"|begin\s+forwarded\s+message\s*:|début\s+du\s+message\s+réexpédié\s*:"
    r"|(?:from|de)\s*:.*\n\s*(?:sent|envoyé|date)\s*:.*\n\s*(?:to|à|cc|subject|objet|pour)\s*:)"
)


def _own_text(text: str) -> str:
    """``text`` without what it quotes: lines starting ``>``, and everything from an ``On … wrote:`` line or a signature (``-- ``) on."""
    body = str(text or "")
    for mark in (_WROTE.search(body), re.search(r"(?m)^-- ?$", body)):
        if mark:
            body = body[: mark.start()]
    return "\n".join(
        line for line in body.splitlines() if not line.lstrip().startswith(">")
    )


def detect_request(text: str) -> str | None:
    """The sentence of ``text`` that asks the reader to do something, or ``None``: precision first.

    A sentence asks when it says ``can/could/would/will you``, starts with ``please`` or
    ``merci de``, or says ``I need you to``, ``would you mind`` and the like (English and
    French), and is not a courtesy (``please find attached``, ``let me know if you have any
    questions``) or a report of someone else's ask. Quoted text is not read.

    >>> detect_request("Hi Ada,\\n\\nCould you send the slides?\\n\\nThanks")
    'Could you send the slides?'
    >>> detect_request("Please find attached the minutes.") is None
    True
    """
    own = _own_text(text)

    def _notice(part: str) -> bool:
        """An absence word in a greeting announces an absence, unless it is what the greeting is about ("re the out of office rota")."""
        found = _AUTOMATED.search(part)
        return bool(found) and not (
            _ABOUT.search(part[: found.start()]) and _GREETING.match(part.strip())
        )

    opening = [
        part
        for part in _SENTENCES.split(own)
        if part.strip()
        and not (
            _GREETING.match(part.strip())
            and not _REQUEST_PATTERNS.search(part)
            and not _notice(part)
        )
    ]  # a greeting that asks something, or announces an absence, is a sentence of its own
    if any(
        _notice(part) for part in opening[:1]
    ):  # an absence notice says so first, after any greeting
        return None
    for sentence in _SENTENCES.split(own):
        sentence = sentence.strip(" \t-*")
        if not sentence or _NOT_A_REQUEST.search(sentence):
            continue
        if _REQUEST_PATTERNS.search(sentence) or _QUESTION_ONLY.match(sentence):
            return sentence
    return None


def request_cases(cases: Any = None) -> list[dict]:
    """The labelled cases a detector is scored on: ``cases`` (a list of ``{text, request}``, or a YAML file holding ``cases:``), else the shipped ones."""
    if cases is None:
        from acquaint.resources import data_yaml

        cases = data_yaml(REQUEST_CASES)
    elif isinstance(cases, (str, os.PathLike)):
        from pathlib import Path

        from acquaint.records import load_yaml

        loaded, errors = load_yaml(Path(cases).read_text(encoding="utf-8"))
        if errors:
            raise AcquaintError(f"{cases}: {errors[0]}")
        cases = loaded
    if isinstance(cases, Mapping):
        cases = cases.get("cases")
    if not isinstance(cases, list) or not all(
        isinstance(c, Mapping)
        and isinstance(c.get("text"), str)
        and isinstance(c.get("request"), bool)
        for c in cases
    ):
        raise AcquaintError("the cases are a list of {text, request: true or false}")
    return [dict(c) for c in cases]


def score_detector(detect: Callable[[str], Any], cases: Sequence[Mapping]) -> dict:
    """How ``detect`` does on labelled ``cases``: ``{cases, tp, fp, fn, tn, precision, recall}`` (precision ``None`` when it found nothing)."""
    tally = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for case in cases:
        found, wanted = bool(detect(case["text"])), bool(case["request"])
        tally[("t" if found == wanted else "f") + ("p" if found else "n")] += 1
    said, real = tally["tp"] + tally["fp"], tally["tp"] + tally["fn"]
    return {
        "cases": len(cases),
        **tally,
        "precision": round(tally["tp"] / said, 3) if said else None,
        "recall": round(tally["tp"] / real, 3) if real else None,
    }


def _inbound_message(item: Mapping) -> Mapping:
    """The message of a correspond work item (``{"key", "message": {...}}``), or the item itself when it is a message."""
    message = item.get("message") if isinstance(item.get("message"), Mapping) else item
    return message


#: Conversation kinds that are always between the operator and one person (Signal's
#: ``person``): a request there opens a row even when correspond gives no audience.
ONE_TO_ONE_KINDS = frozenset({"person"})
#: ``(channel, kind)`` pairs that are always to the operator alone: a message left in their
#: web feedback inbox, a response to their form.
ONE_TO_ONE_CHANNEL_KINDS = frozenset({("webinbox", "inbox"), ("gforms", "form")})


def _recipients(message: Mapping) -> list[str] | None:
    """The addresses a message was sent to (``native.to`` and ``native.cc``, as correspond's
    mail adapter gives them), or ``None`` when the message does not say."""
    native = message.get("native") if isinstance(message.get("native"), Mapping) else {}
    if not any(k in native for k in ("to", "cc")):
        return None
    found: list[str] = []
    for key in ("to", "cc"):
        value = native.get(key)
        if isinstance(value, str):
            value = [value]
        if isinstance(value, (list, tuple)):
            # a trailing separator ("me@example.org, ") names nobody more
            given = [
                str(v).strip().rstrip(",").strip()
                for v in value
                if str(v).strip().rstrip(",").strip()
            ]
            pairs = getaddresses(given)
            if given and (not pairs or any(not a.strip() for _, a in pairs)):
                # a header that does not parse, or only partly ("me@…, undisclosed-recipients:;"):
                # say nothing, not "one" (#133)
                return None
            found += [a.strip().casefold() for _, a in pairs]
    return list(dict.fromkeys(found))


def _bare(address: Any) -> str:
    """An address without its ``<channel>:`` prefix, case folded."""
    text = str(address or "").strip().casefold()
    return text.split(":", 1)[1] if text.startswith("email:") else text


def message_audience(
    message: Mapping,
    conversation: Any,
    *,
    own: Iterable[str] = (),
    author: Any = None,
) -> str:
    """``one``, ``group`` or ``unknown``: who a message was said to.

    What correspond says of the conversation first (its ``audience``), then a kind that
    is always one-to-one (:data:`ONE_TO_ONE_KINDS`, :data:`ONE_TO_ONE_CHANNEL_KINDS`),
    then the message's own recipients: a mailing list (``native.list_id``) is a group;
    an email is one-to-one when, the author and the operator's own addresses (``own``)
    left aside, nobody else is on To or Cc, and one of them was. With no operator address
    known (``own`` empty), an email is never one-to-one: ``unknown``, or ``group`` when
    several people were on it. A channel, a chat or a thread correspond does not place
    stays ``unknown``.

    >>> me = ["me@example.org", "me@example.net"]
    >>> message_audience({"native": {"to": ["me@example.org"], "cc": []}}, {"kind": "address"}, own=me)
    'one'
    >>> message_audience({"native": {"to": ["Me@example.org"], "cc": "me@example.net, ada@example.org"}},
    ...                  {"kind": "address"}, own=me, author="email:ada@example.org")
    'one'
    >>> message_audience({"native": {"to": ["me@example.org"], "cc": "bo@example.org"}}, {"kind": "address"}, own=me)
    'group'
    >>> message_audience({"native": {"to": ["other@example.org"], "cc": []}}, {"kind": "address"}, own=me)
    'unknown'
    >>> message_audience({"native": {"to": ["list@example.org"], "list_id": "<l.example.org>"}}, {})
    'group'
    >>> message_audience({"native": {"to": ["me@example.org"], "cc": ["bo@example.net (unclosed"]}}, {}, own=me)
    'unknown'
    >>> message_audience({}, {"kind": "inbox"})
    'unknown'
    """
    conv = conversation if isinstance(conversation, Mapping) else {}
    kind = conv.get("kind")
    channel = conv.get("channel") or str(conv.get("ref") or "").split(":", 1)[0]
    if conv.get("audience") in ("one", "group"):
        return conv["audience"]
    if kind in ONE_TO_ONE_KINDS or (channel, kind) in ONE_TO_ONE_CHANNEL_KINDS:
        return "one"
    if kind in UNSURE_KINDS:  # a chat's recipients are not on the message
        return "unknown"
    native = message.get("native") if isinstance(message.get("native"), Mapping) else {}
    if native.get("list_id"):
        return "group"
    recipients = _recipients(message)
    if not recipients:
        return "unknown"
    mine = {_bare(a) for a in own if str(a).strip()}
    if mine and not any(r in mine for r in recipients):
        return "unknown"  # the operator in Bcc, or a forward
    others = [r for r in recipients if r not in mine and r != _bare(author)]
    if len(others) > 1 or (others and mine):
        return "group"
    return "one" if mine else "unknown"  # no operator address known: nothing says so


def _inbound_source(ref: str, message_id: str) -> str:
    whole = f"{INBOUND_SOURCE}{ref}#{message_id}"
    if len(whole) <= _MAX_FIELD:
        return whole
    import hashlib

    return (
        f"{INBOUND_SOURCE}sha256:{hashlib.sha256(whole.encode('utf-8')).hexdigest()[:32]}"
    )


def asks_from_inbound(
    items: Iterable[Mapping],
    *,
    resolve: Callable[[str], str | None],
    detect: Callable[[str], str | None] = detect_request,
    own_addresses: Iterable[str] = (),
) -> tuple[list[tuple[str, dict]], list[str], list[str]]:
    """``(proposals, unresolved, skipped)`` for messages people sent the operator (correspond work items, or messages).

    A message whose text ``detect`` finds a request in becomes a proposed ``request`` row
    from its author, waiting on the operator, anchored at the message, its ``source`` the
    message (``correspond-in:<conversation ref>#<message id>``). The row's ``ask`` is a
    gist that holds none of the sender's words (the message stays where it is, named by
    ``source``), and messages in a shared space (:data:`SHARED_KINDS`: an issue, a workspace;
    a conversation correspond says is ``audience: group``; an email with others on To or Cc)
    open none. A request opens a row only when it was said to the operator alone
    (:func:`message_audience`: correspond's ``audience: one``, a one-to-one kind, or an
    email to the operator's recorded address, ``own_addresses``, and nobody else); one
    nobody can place, or to several people, is listed in ``skipped``. The author's handle (correspond's ``address``, ``<channel>:<handle or id>``)
    is linked to a person by ``resolve``; one nobody owns
    is returned in ``unresolved``, never guessed. The operator's own messages and bots'
    are skipped silently; one that cannot make a row is listed in ``skipped``.
    """
    own_addresses = list(own_addresses)
    proposals: list[tuple[str, dict]] = []
    unresolved: list[str] = []
    skipped: list[str] = []
    for n, item in enumerate(items):
        if not isinstance(item, Mapping):
            skipped.append(f"item {n}: not a message")
            continue
        message = _inbound_message(item)
        author = (
            message.get("author") if isinstance(message.get("author"), Mapping) else {}
        )
        if author.get("is_self") or author.get("is_bot"):
            continue
        conversation = message.get("conversation") or {}
        ref = (
            conversation.get("ref") if isinstance(conversation, Mapping) else conversation
        )
        kind = conversation.get("kind") if isinstance(conversation, Mapping) else None
        # what correspond says the conversation is between (its ``audience``): one person, or many
        audience = (
            conversation.get("audience") if isinstance(conversation, Mapping) else None
        )
        if (
            kind in SHARED_KINDS or audience == "group"
        ):  # said to many: rarely the operator's to answer
            continue
        mid, at = message.get("id"), message.get("sent_at")
        if not (ref and mid and at):
            skipped.append(
                f"{item.get('key') or mid or '?'}: no conversation, id or time"
            )
            continue
        gist = detect(str(message.get("text") or ""))
        if not gist:
            continue
        said_to = message_audience(
            message, conversation, own=own_addresses, author=author.get("address")
        )
        if said_to == "group":  # others on To or Cc, or a list: listed, so it is seen
            skipped.append(f"{_inbound_source(str(ref), str(mid))}: a request to several people (others on "
                           "To or Cc, or a mailing list), not proposed; add it with ask-add if it is yours")  # fmt: skip
            continue
        if said_to != "one":  # nothing says it was to the operator alone (#133)
            where = (
                (f"an {kind}" if str(kind)[:1].lower() in "aeiou" else f"a {kind}")
                if kind
                else "a conversation"
            )
            why = (
                "a shared space or a direct message: not told apart"
                if kind in UNSURE_KINDS
                else "no email address of the operator is recorded, so nothing says it was to them"
                if not list(own_addresses) and _recipients(message)
                else "nothing says who else it was to"
            )
            skipped.append(f"{_inbound_source(str(ref), str(mid))}: a request in {where} ({why}), not proposed; "
                           "add it with ask-add if it is yours")  # fmt: skip
            continue
        channel = author.get("channel") or str(ref).split(":", 1)[0]
        handle = author.get(
            "address"
        )  # correspond's ``<channel>:<handle or id>``, the registry's form
        if not (isinstance(handle, str) and handle.startswith(f"{channel}:")):
            who = author.get("handle") or author.get("native_id")
            handle = f"{channel}:{who}" if who else None
        if not handle:
            skipped.append(f"{_inbound_source(str(ref), str(mid))}: no author handle")
            continue
        entity = resolve(handle)
        if entity is None:
            unresolved.append(handle)
            continue
        proposals.append(
            (
                entity,
                {
                    "sender": entity.rsplit("/", 1)[-1],
                    "to": OPERATOR,
                    "ref": str(ref),
                    "at": str(at),
                    # a gist that holds none of their words: the message is the source
                    "ask": f"answer {entity.rsplit('/', 1)[-1]}'s request ({channel})",
                    "kind": "request",
                    "source": _inbound_source(str(ref), str(mid)),
                    "proposed": True,
                },
            )
        )
    return proposals, sorted(set(unresolved)), skipped


def propose_from_inbound(
    store: Any,
    items: Iterable[Mapping],
    *,
    resolve: Callable[[str], str | None],
    detect: Callable[[str], str | None] = detect_request,
    cases: Any = None,
    min_precision: float = MIN_PRECISION,
    write: bool = False,
    own_addresses: Iterable[str] = (),
) -> dict:
    """Open a proposed ``request`` row, waiting on the operator, for each message in ``items`` that asks them something (:func:`asks_from_inbound`).

    The detector is scored on labelled ``cases`` first (:func:`request_cases`, the shipped
    ones by default): with ``write``, nothing is written unless it reaches ``min_precision``
    on at least :data:`MIN_CASES` cases (people agree on what is a request only so far, so a
    detector is trusted for precision, not recall). A message already turned into a row is
    not opened again. The result says what was (or would be) added, and the ``score``.
    """
    items = list(items)
    score = score_detector(detect, request_cases(cases))
    if write and (
        score["cases"] < MIN_CASES
        or score["tp"] < MIN_FOUND
        or (score["precision"] or 0) < min_precision
    ):
        raise AcquaintError(
            f"the request detector reached precision {score['precision']} finding {score['tp']} request(s) in "
            f"{score['cases']} labelled case(s); writing rows needs {min_precision}, finding at least {MIN_FOUND} "
            f"in at least {MIN_CASES}: nothing written"
        )
    proposals, unresolved, skipped = asks_from_inbound(
        items, resolve=resolve, detect=detect, own_addresses=own_addresses
    )
    added = _open_proposals(store, proposals, skipped=skipped, write=write)
    return {
        "messages": len(items),
        "added": added,
        "unresolved": unresolved,
        "skipped": skipped,
        "score": score,
    }


def _party_key(value: Any) -> str:
    """A party as a row compares it: case folded, a folder prefix (``people/``) and separators dropped."""
    text = str(value or "").strip().casefold().rsplit("/", 1)[-1]
    return re.sub(r"[\s_.-]+", "-", text)


def same_message(row: Mapping, ref: Any, at: Any, sender: Any) -> bool:
    """Whether ``row`` was opened from the message at ``ref``, ``at`` (any offset), by ``sender`` (any spelling of the slug)."""
    if str(row.get("ref") or "") != str(ref or "") or _party_key(
        row.get("from")
    ) != _party_key(sender):
        return False
    try:
        return _moment(row.get("at"), "at") == _moment(at, "at")
    except AcquaintError:
        return False


#: The ``source`` of a row opened from a sent record: the record's id, then which promise it is.
_SENT_ROW = re.compile(
    rf"^{re.escape(SENT_SOURCE)}(?P<record>.+?)(?P<promise>/promise\d+)?$"
)


def _sent_record(row: Mapping) -> str | None:
    """The id of the sent record ``row`` was opened from; ``None`` when it was not. A promise
    recorded by hand may cite the bare record: only a ``/promiseN`` source is a promise's own."""
    found = _SENT_ROW.match(str(row.get("source") or ""))
    if found and bool(found["promise"]) == (row.get("kind") == "promise"):
        return found["record"]
    return None


def _same_ask(row: Mapping, fields: Mapping) -> bool:
    """Whether ``row`` already holds the ask a proposal's ``fields`` describe.

    The same ``source`` is the same ask, settled or not. An open row of the same message is
    too (the round may have recorded it itself), except that one message can hold an awaited
    reply and several promises: a sent record's own rows are told apart by their ``source``,
    and any other row by whether it is a promise. An offer is not one: what was promised in
    the same message is still proposed.
    """
    held, proposed = _sent_record(row), _sent_record(fields)
    if row.get("source") == fields["source"] and held == proposed:
        return True
    if row.get("state") != "open" or not same_message(
        row, fields["ref"], fields["at"], fields["sender"]
    ):
        return False
    if held is not None and held == proposed:
        return False
    return (row.get("kind") == "promise") == (fields.get("kind") == "promise")


def _open_proposals(
    store: Any, proposals: Sequence[tuple[str, dict]], *, skipped: list[str], write: bool
) -> list[dict]:
    """Add each proposal to its person's ledger, unless a row there holds it already (:func:`_same_ask`; a dry run counts the rows it would add)."""
    try:
        own = store.operator_key()
    except AcquaintError:
        own = None
    added: list[dict] = []
    planned: dict[
        str, list[dict]
    ] = {}  # a dry run's rows: two handles of one person count once
    for entity_key, fields in proposals:
        if entity_key == own:  # a message to or from oneself awaits nobody
            continue
        entity = Entity(store, entity_key)

        def add(rows, fields=fields):
            message = (fields["ref"], fields["at"], fields["sender"])
            promised = fields.get("kind") == "promise"
            if promised and any(
                row.get("kind") == "promise"
                and row.get("ask") == fields["ask"]
                and same_message(row, *message)
                for row in rows
            ):  # settled or not: a promise that was kept is no news
                return rows, None
            held = [row for row in rows if _same_ask(row, fields)]
            if held:
                if promised and not any(
                    row.get("source") == fields["source"] for row in held
                ):
                    skipped.append(f"{fields['source']}: a promise ({fields['ask']!r}), not proposed for {entity.slug}: {held[0].get('id')} is an "
                                   "open promise of the same message; add it with ask-add if it is another one")  # fmt: skip
                return rows, None
            made = new_ask(rows, **fields)
            return [*rows, made], made

        try:
            if write:
                made = update_rows(entity, ASKS_FILE, add)
            else:
                rows = planned.setdefault(entity_key, list(read_asks(entity)))
                rows[:], made = add(rows)
        except AcquaintError as error:  # one bad record never stops the others
            skipped.append(f"{fields['source']} for {entity.slug}: {error}")
            continue
        if made is not None:
            added.append({"entity": entity.slug, "key": entity.key, **made})
    return added


# ----------------------------------------------------------- rows a register keeps (#127)

#: ``register: "<name>:<code>"`` on a row: the ask was filed in a register, which keeps its state.
_REGISTER = re.compile(r"^([a-z][a-z0-9_-]{0,39}):(\S.{0,99})$")


def _register(value: Any) -> str:
    text = str(value or "").strip()
    if not _REGISTER.match(text):
        raise AcquaintError(
            f"register is <name>:<code> (a lower-case name, then the register's own code), not {text!r}"
        )
    return text


def read_register(
    row: Mapping, registers: Mapping[str, Callable[[str], Any]] | None
) -> dict:
    """What the register a row names says of its ask: ``{"name", "code", "phase", "error"}``.

    ``registers`` maps a register's name to a reader: ``reader(code)`` returns the ask's
    phase (one of :data:`ASK_PHASES`) or its state (one of :data:`ASK_STATES`, read as its
    phase). The ledger never copies it: a register nobody can read gives ``phase`` ``None``
    and says why in ``error``.
    """
    name, _, code = str(row.get("register") or "").partition(":")
    out: dict[str, Any] = {"name": name, "code": code, "phase": None, "error": None}
    reader = (registers or {}).get(name)
    if reader is None:
        out["error"] = f"no reader for the register {name!r}"
        return out
    try:
        said = str(reader(code) or "").strip().lower()
    except Exception as error:  # noqa: BLE001 - a register's reader may raise anything
        out["error"] = f"{name} could not be read: {type(error).__name__}: {error}"
        return out
    phase = (
        said
        if said in ASK_PHASES
        else (_STATE_PHASE.get(said) or ("requested" if said == "open" else None))
    )
    if phase is None:
        out["error"] = f"{name} said {said!r} of {code}, which is no phase or state"
    out["phase"] = phase
    return out


def cached_registers(
    registers: Mapping[str, Callable[[str], Any]] | None,
) -> dict[str, Callable[[str], Any]] | None:
    """The same readers, each answering a code once: a listing, its views and its digest
    lines read a register once per ask, however many times they ask (wrapping twice is
    harmless). An error is not cached.

    >>> calls = []
    >>> regs = cached_registers({"r": lambda code: calls.append(code) or "promised"})
    >>> regs["r"]("A"), regs["r"]("A"), calls
    ('promised', 'promised', ['A'])
    """
    if not registers:
        return registers  # type: ignore[return-value]
    out = {}
    for name, reader in registers.items():
        if getattr(reader, "_acquaint_cached", False):
            out[name] = reader
            continue
        out[name] = _memo(reader)
    return out


def _memo(reader: Callable[[str], Any]) -> Callable[[str], Any]:
    seen: dict[str, Any] = {}

    def cached(code: str) -> Any:
        if code not in seen:
            seen[code] = reader(code)
        return seen[code]

    cached._acquaint_cached = True  # type: ignore[attr-defined]
    return cached


def registers_for(rows: Sequence[Any]) -> dict[str, Callable[[str], Any]] | None:
    """The configured register readers, each answering a code once, when a row is kept in
    a register; else ``None``. The config is read only then, and one that cannot be read
    gives no readers (each such row then says so), so it never hides a ledger."""
    if not any(isinstance(r, Mapping) and r.get("register") for r in rows):
        return None
    try:
        return cached_registers(configured_registers())
    except AcquaintError:
        return {}


def configured_registers(path: Any = None) -> dict[str, Callable[[str], Any]]:
    """The register readers the config names (``[registers]`` in config.toml: ``<name> = "module:attr"``), imported when first called; one that does not import raises when read, so the row says why."""
    import tomllib
    from pathlib import Path

    from acquaint.store import config_path

    where = Path(path) if path else config_path()
    if not where.is_file():
        return {}
    try:
        table = tomllib.loads(where.read_text(encoding="utf-8")).get("registers") or {}
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise AcquaintError(f"{where}: {error}") from None
    if not isinstance(table, Mapping):
        raise AcquaintError(f'{where}: [registers] is a table of <name> = "module:attr"')

    def lazy(spec: str) -> Callable[[str], Any]:
        def reader(code: str) -> Any:
            import importlib

            module, _, attr = str(spec).partition(":")
            if not (module and attr):
                raise AcquaintError(f"{spec!r} is not module:attr")
            return getattr(importlib.import_module(module), attr)(code)

        return reader

    return {str(name): lazy(spec) for name, spec in table.items()}


# ---------------------------------------------------------------------------- said


def new_said(
    rows: Sequence[dict],
    *,
    ref: str,
    at: str,
    readers: Sequence[str],
    claims: Sequence[str],
    rests_on: Sequence[str] = (),
    recorded: str | None = None,
    sendlog: str | None = None,
) -> dict:
    """The row for one message the operator sent: gists of its asks and claims, and what the message rests on (never its text).

    ``sendlog`` is the key of correspond's record of the send, so each fact about a send
    (its recipients, its time, its fingerprint) has one store.
    """
    readers = [_party(r, "a reader") for r in readers if str(r).strip()]
    claims = [_gist(c, "a claim") for c in claims if str(c).strip()]
    if not (readers and claims):
        raise AcquaintError("a statement needs its readers and at least one claim")
    if len(claims) > MAX_CLAIMS:
        raise AcquaintError(
            f"{len(claims)} claims: {MAX_CLAIMS} at most per message (gists, not the message)"
        )
    rests_on = [r for r in rests_on if str(r).strip()]
    if len(readers) > MAX_READERS or len(rests_on) > MAX_REFS:
        raise AcquaintError(
            f"at most {MAX_READERS} readers and {MAX_REFS} rests-on references per message (references, not the message)"
        )
    if sum(_words(c) for c in claims) > MAX_ROW_WORDS:
        raise AcquaintError(
            f"more than {MAX_ROW_WORDS} words of claims in all: a gist of the message, not the message"
        )
    for (
        ref_text
    ) in rests_on:  # a reference is a token (a record, an issue, a report id), not prose
        if len(str(ref_text).split()) > 1 or len(str(ref_text)) > MAX_REF_CHARS:
            raise AcquaintError(
                f"a rests-on reference is one word of at most {MAX_REF_CHARS} characters (issue:owner/repo#4), not {str(ref_text)[:30]!r}..."
            )
    return {
        "id": _next_id(rows, "s"),
        "ref": _short(ref, "ref"),
        "at": _iso(at, "at"),
        "readers": readers,
        "claims": claims,
        "rests_on": [
            _short(r, "a rests-on reference") for r in rests_on if str(r).strip()
        ],
        "recorded": _today(recorded),
        **({"sendlog": _short(sendlog, "sendlog")} if sendlog else {}),
    }


def correct_said(
    row: dict, *, note: str, anchor: str, recorded: str | None = None
) -> dict:
    """Record that a statement turned out wrong or was withdrawn: appended to ``corrections``; the row itself is never rewritten."""
    row.setdefault("corrections", []).append(
        {
            "note": _gist(note, "the correction"),
            "anchor": _anchor(anchor),
            "recorded": _today(recorded),
        }
    )
    return row


def list_said(
    rows: Sequence[dict],
    *,
    to: str | None = None,
    rests_on: str | None = None,
    since: str | None = None,
) -> list[dict]:
    """The well-formed statements, oldest first; only those to one reader, resting on one reference (exact, or a prefix such as ``issue:owner/repo``), or since a time."""
    floor = _moment(since, "since") if since else None
    reader = (OPERATOR if to.lower() == OPERATOR else to) if to else None
    chosen = []
    for row in rows:
        if _said_shape(row):
            continue
        if reader and reader not in row["readers"]:
            continue
        if rests_on and not any(
            r == rests_on or r.startswith(rests_on) for r in row.get("rests_on", [])
        ):
            continue
        if floor and _moment(row["at"], "at") < floor:
            continue
        chosen.append(row)
    return sorted(chosen, key=lambda r: _moment(r["at"], "at"))


def _resolve(store: Any, name: str, cache: dict) -> str | None:
    """A reader's record key (an id, a handle, an address), or ``None`` when it names no one record."""
    if name not in cache:
        from acquaint.disclosure import person_key

        try:
            key = None if name == OPERATOR else person_key(store, name)
            if key is None and name != OPERATOR and ("@" in name or ":" in name):
                key = _identity_index(store, cache).get(_handle_form(name))
            cache[name] = key
        except (
            Exception
        ):  # an unreadable record must not hide the others: the reader stays unresolved
            cache[name] = None
    return cache[name]


def _handle_form(handle: str) -> tuple[str | None, str]:
    from acquaint.lookup import normalise_handle

    platform, _, value = handle.partition(":") if ":" in handle else (None, "", handle)
    platform = platform.lower() if platform else ("email" if "@" in value else None)
    return platform, normalise_handle(platform, value)


def _identity_index(store: Any, cache: dict) -> dict:
    """``{(platform, handle): record key}`` for every handle exactly one record owns: built once per ``cache``, not once per reader."""
    if "\0index" not in cache:
        from acquaint.lookup import USABLE_STATUSES, identity_status as _identity_status

        seen: dict[tuple, set] = {}
        for key in store:
            try:
                identities = Entity(store, key).identities
            except Exception:  # one unreadable record must not hide the others
                continue
            for identity in identities:
                if _identity_status(identity) not in USABLE_STATUSES:
                    continue  # a former address is not the person: whoever has it now is not them
                platform = str(identity.get("platform", "")).lower()
                seen.setdefault(
                    (
                        platform,
                        _handle_form(f"{platform}:{identity.get('value', '')}")[1],
                    ),
                    set(),
                ).add(key)
        cache["\0index"] = {
            form: next(iter(keys)) for form, keys in seen.items() if len(keys) == 1
        }
    return cache["\0index"]


def store_said(store: Any, *, unreadable: list[str] | None = None) -> list[dict]:
    """Every well-formed statement of every record of ``store``, oldest first.

    The register is one query across the store, wherever each message was recorded: a
    message to a group is stored once, on any record (by convention the operator's own),
    and found by its readers. Each row says where it is held (``stored_on``) and which record
    each reader is (``reader_keys``, ``None`` for a reader no record answers to). A record
    whose file does not parse is skipped, and its key is appended to ``unreadable`` when given
    (``lint`` reports it as well): a caller that shows the register must say so.
    """
    found, cache = [], {}
    for key in store:
        try:
            rows = read_said(Entity(store, key))
        except AcquaintError:
            if unreadable is not None:
                unreadable.append(key)
            continue
        for row in list_said(rows):
            found.append(
                {
                    **row,
                    "stored_on": key,
                    "reader_keys": [_resolve(store, r, cache) for r in row["readers"]],
                }
            )
    return sorted(found, key=lambda r: _moment(r["at"], "at"))


def said_to(store: Any, entity: Entity, rows: Sequence[dict] | None = None) -> list[dict]:
    """The statements whose readers include ``entity`` (a reader resolved to its record: by id, handle, address or key), or that are stored on it.

    ``rows`` are the register already read (:func:`store_said`); omit to read it.
    """
    rows = store_said(store) if rows is None else rows
    return [
        r for r in rows if entity.key in r["reader_keys"] or r["stored_on"] == entity.key
    ]


def _normal(text: Any) -> str:
    """Case-, accent- and separator-blind form of a text, for matching names."""
    import unicodedata

    plain = unicodedata.normalize("NFKD", str(text))
    plain = "".join(
        c
        for c in plain
        if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    ).casefold()
    return " ".join(re.sub(r"[-_]+", " ", plain).split())


#: A term at least this long (or in a script written without spaces) is matched anywhere in a text, so
#: "Herons", "HeronCorp" and "#HeronLaunch" name Heron; shorter ones ("H.", "al") only as whole words.
_SUBSTRING_FROM = 4


def mentions(terms: Sequence[str], *texts: Any) -> bool:
    """Whether any of ``texts`` (strings, or lists of strings) names one of ``terms``, ignoring case, accents, hyphens and underscores.

    A term of four characters or more matches anywhere in a text (failing closed); a shorter one only as a whole word.

    >>> mentions(["Heron", "H."], "Heron ships in March", ["x"])
    True
    >>> mentions(["H."], "Launch moved to March.")
    False
    >>> mentions(["Heron"], "#HeronLaunch and Herons")
    True
    >>> mentions(["the bird project"], "THE-BIRD_project slipped")
    True
    >>> mentions(["José"], "ask jose")
    True
    >>> mentions(["苍鹭"], "关于苍鹭项目")
    True
    """
    flat = [t for x in texts for t in (x if isinstance(x, (list, tuple)) else [x])]
    haystack = _normal(" ".join(map(str, flat)))
    for term in terms:
        if not (n := _normal(term)):
            continue
        spaceless = any(
            ord(c) > 0x2E7F for c in n
        )  # CJK, kana, Hangul, Thai ...: no word boundaries
        if len(n) >= _SUBSTRING_FROM or spaceless:
            if n in haystack:
                return True
        elif re.search(rf"(?<!\w){re.escape(n)}(?!\w)", haystack):
            return True
    return False


#: What a brief or pack knows about the audience it must stay within (see ``compose_brief``'s ``register_context``).
Audience = Mapping[str, Any]


_TAG_RE = re.compile(r"\[\s*(label|sealed[-_ ]?from)\b", re.IGNORECASE)


def within_audience(
    store: Any,
    rows: Sequence[dict],
    context: Audience,
    *,
    readers_of: Callable[[dict], Sequence[str]],
    project: Callable[[dict], dict],
) -> tuple[list[dict], int]:
    """``(shown, left_out)``: the rows (as ``project(row)``, an explicit allowlist of fields) a drafter writing for this audience may be handed.

    A row is shown only if (1) the audience is complete (a named list of everyone who
    will read it) and **everyone in the audience was a reader of the row**: the row was told
    to all of them already, so nobody learns it from the draft. A row told to fewer people,
    or to people who are not all resolvable to records, or with no reader, is left out; the
    conversation it was said in does not count (a thread gains readers, a mailbox is
    everyone's). And (2) nothing it shows names a record the ceiling says not to identify
    or carries a label or seal tag. The caller counts what is left out.
    """
    terms, audience, cache = (
        context.get("terms", []),
        set(context.get("reader_keys", [])),
        {},
    )
    shown = []
    for row in rows:
        # the keys that :func:`store_said` computed (marked by ``stored_on``) are trusted;
        # a row never vouches for its own readers, so any other row is resolved here
        keys = row.get("reader_keys") if "stored_on" in row else None
        if keys is None:
            keys = [_resolve(store, r, cache) for r in readers_of(row) if r != OPERATOR]
        told = {k for k in keys if k is not None}
        everyone_told = (
            bool(context.get("complete")) and bool(audience) and audience <= told
        )
        view = project(row)
        if "readers" in view and len(keys) == len(view["readers"]):
            # the drafter learns who was told only among the people it writes for: another
            # reader (a Bcc, someone with no record) is not named
            view["readers"] = [r for r, k in zip(view["readers"], keys) if k in audience]
        flat = [
            v
            for value in view.values()
            for v in (value if isinstance(value, (list, tuple)) else [value])
        ]
        flat += [x for v in flat if isinstance(v, Mapping) for x in v.values()]
        if (
            everyone_told
            and not any(_TAG_RE.search(str(v)) for v in flat)
            and not mentions(terms, *flat)
        ):
            shown.append(view)
    return shown, len(rows) - len(shown)


def project_statement(row: Mapping) -> dict:
    """The fields of a register row a brief or pack may print, and nothing else (what is checked is what is shown)."""
    return {
        "id": row["id"],
        "at": row["at"],
        "ref": row["ref"],
        "readers": list(row["readers"]),
        "claims": list(row["claims"]),
        # what a message rests on may be private provenance a reader of the draft never saw:
        # the drafter learns only that it rests on something (the operator has the refs)
        "rests_on_count": len(row.get("rests_on", [])),
        "corrections": [
            {"recorded": str(c.get("recorded", "")), "note": str(c.get("note", ""))}
            for c in row.get("corrections", [])
            if isinstance(c, Mapping)
        ],
    }


def project_ask(row: Mapping) -> dict:
    """The fields of an ask row a pack may print, and nothing else (what is checked is what is shown)."""
    return {
        k: row[k]
        for k in (
            "id",
            "kind",
            "from",
            "to",
            "ref",
            "at",
            "ask",
            "state",
            "next",
            "thread",
        )
        if k in row
    }


# ---------------------------------------------------------------------------- lint


def _newest_item(body: str) -> datetime | None:
    """The newest ``[at: …]`` anchor of the digest's items (a comment or a code fence does not count)."""
    found = []
    for _, _, item in sectioned_items(blank_frontmatter(body)):
        for raw in re.findall(r"\[at:\s*([^\]]+?)\s*\]", item):
            try:
                found.append(_moment(raw, "at"))
            except AcquaintError:
                continue
    return max(found, default=None)


def ask_problems(
    entity: Entity, *, today: str | None = None, stale_days: int = DFLT_STALE_DAYS
) -> list[tuple[str, str, str, str]]:
    """``(severity, file, rule, message)`` for the ledger and the digests it should agree with.

    Errors: a file that does not parse, a malformed or duplicate row, an unknown state or
    kind, a closed row without an anchor. Warnings (the staleness the digests alone cannot
    show): a digest holding items newer than its watermark; an open row whose last re-check
    (the anchor of its last history entry) is over ``stale_days`` days old; an open row whose
    exchange (the same ``thread``) was answered or declined in another conversation; a
    digest of a conversation with open rows that was last checked over ``stale_days`` ago.
    """
    found: list[tuple[str, str, str, str]] = []
    now = _moment(_today(today) + "T00:00:00+00:00", "today")

    def add(severity: str, file: str, rule: str, message: str) -> None:
        found.append((severity, file, rule, message))

    def age_days(value: Any) -> float | None:
        try:
            return (now - _moment(value, "time")).total_seconds() / 86400
        except AcquaintError:
            return None

    rows: dict[str, list[dict]] = {}
    for file, reader in ((ASKS_FILE, read_asks), (SAID_FILE, read_said)):
        try:
            rows[file] = reader(entity)
        except AcquaintError as error:
            add("error", file, "unparseable", str(error).split(": ", 1)[-1])
            rows[file] = []

    asks = []
    seen: set[str] = set()
    for row in rows[ASKS_FILE]:
        if problem := _ask_shape(row):
            add("error", ASKS_FILE, "malformed-row", problem)
            continue
        if str(row["id"]) in seen:
            add("error", ASKS_FILE, "duplicate-id", f"two asks are called {row['id']}")
        seen.add(str(row["id"]))
        if row["state"] not in ASK_STATES or row["kind"] not in ASK_KINDS:
            add(
                "error",
                ASKS_FILE,
                "unknown-state",
                f"{row['id']}: state {row['state']!r} / kind {row['kind']!r} is not in the vocabulary",
            )
            continue
        if "phase" in row and row["state"] != "superseded":
            if row["phase"] not in ASK_PHASES:
                add(
                    "error",
                    ASKS_FILE,
                    "unknown-phase",
                    f"{row['id']}: phase {row['phase']!r} is not in the vocabulary",
                )
            elif PHASE_STATE[row["phase"]] != row["state"]:
                add(
                    "error",
                    ASKS_FILE,
                    "phase-state-mismatch",
                    f"{row['id']}: phase {row['phase']} reads as {PHASE_STATE[row['phase']]}, but its state is {row['state']}",
                )
        history = row.get("history") or []
        if row["state"] != "open" and not (history and history[-1].get("anchor")):
            add(
                "error",
                ASKS_FILE,
                "closed-without-anchor",
                f"{row['id']} is {row['state']} but no message anchors the change",
            )
        asks.append(row)
    for row in rows[SAID_FILE]:
        if problem := _said_shape(row):
            add("error", SAID_FILE, "malformed-row", problem)

    for row in asks:
        if row["state"] != "open" or row.get(
            "register"
        ):  # a register row is checked in its register
            continue
        history = row.get("history") or []
        last = (history[-1].get("anchor") if history else None) or row["at"]
        days = age_days(last)
        if (
            days is None
        ):  # a permalink anchor has no time: the day it was recorded stands in
            recorded = history[-1].get("recorded") if history else None
            days = age_days(f"{str(recorded)[:10]}T00:00:00+00:00") if recorded else None
        if days is not None and days > stale_days:
            add(
                "warning",
                ASKS_FILE,
                "ask-unchecked",
                f"{row['id']} has been open since {row['at']}; the last message it was re-checked against is {last} (over {stale_days} days ago)",
            )
        elsewhere = [
            o
            for o in asks
            if row.get("thread")
            and o is not row
            and o.get("thread") == row["thread"]
            and o["ref"] != row["ref"]
            and o["state"] in ("answered", "declined")
        ]
        if elsewhere:
            add(
                "warning",
                ASKS_FILE,
                "settled-elsewhere",
                f"{row['id']} is open, but {elsewhere[0]['id']} (same thread {row['thread']!r}, in {elsewhere[0]['ref']}) is {elsewhere[0]['state']}",
            )

    open_refs = {r["ref"] for r in asks if r["state"] == "open"}
    ledger_refs = {r["ref"] for r in asks}
    for d in digests(entity):
        if d["ref"] in ledger_refs and d["file"] in entity:
            bullets = [
                item
                for section, _, item in sectioned_items(
                    blank_frontmatter(entity[d["file"]])
                )
                if section == "Open threads" and "superseded" not in item.lower()
            ]
            if bullets:
                add(
                    "warning",
                    d["file"],
                    "open-threads-in-two-places",
                    f"{len(bullets)} bullet(s) under Open threads, but the asks ledger holds this conversation's asks: keep them in the ledger only (`acquaint asks <id> --ref {d['ref']}` is the view)",
                )
        newest = _newest_item(entity[d["file"]]) if d["file"] in entity else None
        through = (d["through"] or {}).get("content")
        try:
            mark = _moment(through, "through") if through else None
        except AcquaintError:
            mark = None
        if newest is not None and (mark is None or newest > mark):
            add(
                "warning",
                d["file"],
                "digest-ahead-of-watermark",
                f"holds items up to {newest.isoformat()} but its content watermark is {through or '(none)'}",
            )
        if d["ref"] in open_refs:
            checked = d["checked"] or through
            days = age_days(checked) if checked else None
            if days is None or days > stale_days:
                add(
                    "warning",
                    d["file"],
                    "sweep-stale",
                    f"{d['ref']} has open asks but was last checked {d['checked'] or '(never)'} (over {stale_days} days ago)",
                )
    return found
