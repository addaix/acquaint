# acquaint.asks

The asks ledger and the statement register: what was asked or promised, and what the operator said.

Two files beside an entity’s entry file, both YAML a person can read and fix:

`asks.yaml` – one row per request, question, offer or promise across **all** of the
entity’s conversations (the digests’ “Open threads” bullets cannot be closed by an answer
that arrives in another conversation; the ledger can):

```yaml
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
```

`phase` follows the request through its conversation for action (Winograd and Flores):
`requested` → (`countered`) → `promised` → `delivered` → `satisfied`, with the exits
`declined`, `withdrawn`, `reneged` and `lapsed`. It sits **beside** `state`, which
every reader already knows, and each phase reads as one state ([`PHASE_STATE`](#acquaint.asks.PHASE_STATE)): a
reader that knows only `state` keeps working. Rows written before phases existed get one
from their state with [`migrate_asks()`](#acquaint.asks.migrate_asks) (expand, then migrate; dropping `state` for the
phase is a later, separate step). Who holds the next move follows the phase
([`whose_move()`](#acquaint.asks.whose_move)); whether the ask is overdue is computed from its dates and never stored
([`ask_view()`](#acquaint.asks.ask_view)). The follow-up clock is not kept here: an openloops `waiting` loop per
open ask, linked by the ask’s id, owns it.

Rows open from four places: a round’s reading (`ask-add`), the operator’s sent messages
([`propose_from_sent()`](#acquaint.asks.propose_from_sent): an awaited reply, and the promises the message made), messages
that ask the operator for something ([`propose_from_inbound()`](#acquaint.asks.propose_from_inbound), gated on a labelled
evaluation set), and a register that keeps an ask’s state itself (`register`: its phase is
read from there by [`read_register()`](#acquaint.asks.read_register), never copied).

`said.yaml` – one row per message the operator sent: where and when, to whom, the asks
and claims it made (gists, **never the message text**), and what the message rests on (a
decision record, an issue, a report, a measurement). Withdrawing a finding starts with one
query (`said --rests-on <ref>`), not a search of every conversation.

Both keep two times: `at` (when it was true) and `recorded` (when it was written down).
A later correction is a new `history` or `corrections` entry, never a rewrite. A row
changes state only with an anchor (the message that changed it), and an agent’s row is a
proposal until the round that read the message confirms it. A row a hand edit left
malformed is skipped by the listings and reported by [`ask_problems()`](#acquaint.asks.ask_problems); it is never
dropped from the file.

```pycon
>>> row = new_ask([], sender="me", to="ada-lovelace", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send the numbers", recorded="2026-11-04")
>>> row["id"], row["next"], row["state"]
('a1', 'ada-lovelace', 'open')
```

### Module Attributes

| [`OPERATOR`](#acquaint.asks.OPERATOR)        | How the operator is written in `from`, `to`, `next` and `readers` (any case is read as this).                              |
|------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| [`ASK_PHASES`](#acquaint.asks.ASK_PHASES)      | The steps of a conversation for action, the open ones first.                                                               |
| [`PHASE_STATE`](#acquaint.asks.PHASE_STATE)     | The state each phase reads as, for a reader that knows only `state`.                                                       |
| [`DATE_BASES`](#acquaint.asks.DATE_BASES)      | said in a message, or inferred by whoever wrote the row.                                                                   |
| [`MAX_WORDS`](#acquaint.asks.MAX_WORDS)       | more words, characters or claims than these is refused.                                                                    |
| [`DFLT_STALE_DAYS`](#acquaint.asks.DFLT_STALE_DAYS) | A row nobody re-checked for this many days is stale (see [`ask_problems()`](#acquaint.asks.ask_problems)). |
| [`INBOUND_SOURCE`](#acquaint.asks.INBOUND_SOURCE)  | What a row opened from a message someone sent the operator names as its `source`.                                          |
| [`MIN_PRECISION`](#acquaint.asks.MIN_PRECISION)   | The precision a detector must reach on the cases before it writes a row.                                                   |
| [`MIN_CASES`](#acquaint.asks.MIN_CASES)       | The fewest labelled cases a precision is believed on.                                                                      |

### Functions

| [`ask_problems`](#acquaint.asks.ask_problems)(entity, \*[, today, stale_days])      | `(severity, file, rule, message)` for the ledger and the digests it should agree with.                                                                                                                                                                                                             |
|-----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`ask_view`](#acquaint.asks.ask_view)(row, \*[, now, registers])                | What is computed about a row and never stored: its phase, whose move it is, and which date it is past (`overdue`: `respond_by` while nobody answered, `complete_by` until it is delivered; `None` when neither).                                                                                   |
| [`asks_from_inbound`](#acquaint.asks.asks_from_inbound)(items, \*, resolve[, ...])       | `(proposals, unresolved, skipped)` for messages people sent the operator (correspond work items, or messages).                                                                                                                                                                                     |
| [`asks_from_sent`](#acquaint.asks.asks_from_sent)(records, \*, resolve[, skipped])    | `(proposals, unresolved)` for correspond's sent records that expect a reply.                                                                                                                                                                                                                       |
| [`cached_registers`](#acquaint.asks.cached_registers)(registers)                        | The same readers, each answering a code once: a listing, its views and its digest lines read a register once per ask, however many times they ask (wrapping twice is harmless).                                                                                                                    |
| [`configured_registers`](#acquaint.asks.configured_registers)([path])                       | The register readers the config names (`[registers]` in config.toml: `<name> = "module:attr"`), imported when first called; one that does not import raises when read, so the row says why.                                                                                                        |
| [`registers_for`](#acquaint.asks.registers_for)(rows)                                | The configured register readers, each answering a code once, when a row is kept in a register; else `None`.                                                                                                                                                                                        |
| [`detect_request`](#acquaint.asks.detect_request)(text)                               | The sentence of `text` that asks the reader to do something, or `None`: precision first.                                                                                                                                                                                                           |
| [`propose_from_inbound`](#acquaint.asks.propose_from_inbound)(store, items, \*, resolve)    | Open a proposed `request` row, waiting on the operator, for each message in `items` that asks them something ([`asks_from_inbound()`](#acquaint.asks.asks_from_inbound)).                                                                                                               |
| [`propose_from_sent`](#acquaint.asks.propose_from_sent)(store, \*, resolve[, read, ...]) | Open a proposed `request` row (an awaited reply) for each sent message that expects one, on the record of each recipient: [`asks_from_sent()`](#acquaint.asks.asks_from_sent) over `read(since=since)` (correspond's records by default).                                            |
| [`read_register`](#acquaint.asks.read_register)(row, registers)                      | What the register a row names says of its ask: `{"name", "code", "phase", "error"}`.                                                                                                                                                                                                               |
| [`request_cases`](#acquaint.asks.request_cases)([cases])                             | The labelled cases a detector is scored on: `cases` (a list of `{text, request}`, or a YAML file holding `cases:`), else the shipped ones.                                                                                                                                                         |
| [`score_detector`](#acquaint.asks.score_detector)(detect, cases)                      | How `detect` does on labelled `cases`: `{cases, tp, fp, fn, tn, precision, recall}` (precision `None` when it found nothing).                                                                                                                                                                      |
| [`read_correspond_sent`](#acquaint.asks.read_correspond_sent)([since])                      | The default reader for [`propose_from_sent()`](#acquaint.asks.propose_from_sent): correspond's outbound records that were sent (`correspond drafts --state sent`); [`asks_from_sent()`](#acquaint.asks.asks_from_sent) keeps those that expect a reply or carry promises. |
| [`confirm_ask`](#acquaint.asks.confirm_ask)(row, \*, anchor[, recorded])           | Turn an agent's proposed row into a confirmed one; `anchor` is the message the round read.                                                                                                                                                                                                         |
| [`correct_said`](#acquaint.asks.correct_said)(row, \*, note, anchor[, recorded])    | Record that a statement turned out wrong or was withdrawn: appended to `corrections`; the row itself is never rewritten.                                                                                                                                                                           |
| [`find_row`](#acquaint.asks.find_row)(rows, row_id[, what])                     | The row called `row_id` (ids compare as text); raises, listing the ids, when there is none.                                                                                                                                                                                                        |
| [`ledger_lock`](#acquaint.asks.ledger_lock)(entity, file, \*[, timeout, stale])    | Hold the exclusive right to change `file` (`asks.yaml`, `log`, `digests`) of `entity`.                                                                                                                                                                                                             |
| [`list_asks`](#acquaint.asks.list_asks)(rows, \*[, on, open_only, ref, ...])     | The well-formed rows, oldest ask first (by time, not by text); `on="me"` keeps the open ones waiting on the operator, `on="them"` the open ones waiting on someone else.                                                                                                                           |
| [`list_said`](#acquaint.asks.list_said)(rows, \*[, to, rests_on, since])         | The well-formed statements, oldest first; only those to one reader, resting on one reference (exact, or a prefix such as `issue:owner/repo`), or since a time.                                                                                                                                     |
| [`mentions`](#acquaint.asks.mentions)(terms, \*texts)                           | Whether any of `texts` (strings, or lists of strings) names one of `terms`, ignoring case, accents, hyphens and underscores.                                                                                                                                                                       |
| [`migrate_asks`](#acquaint.asks.migrate_asks)(rows)                                 | Give every well-formed row without a phase the one its state reads as; how many changed.                                                                                                                                                                                                           |
| [`move_ask`](#acquaint.asks.move_ask)(row, \*, phase, anchor, by[, note, ...])  | Move a row to its next `phase`, with the `anchor` of the message (or the moment) that moved it and who moved it (`by`: a party, `me` for the operator, or `timer`).                                                                                                                                |
| [`new_ask`](#acquaint.asks.new_ask)(rows, \*, sender, to, ref, at, ask[, ...]) | The new open row for an ask made at `at` in conversation `ref` (it is not added to `rows`).                                                                                                                                                                                                        |
| [`new_said`](#acquaint.asks.new_said)(rows, \*, ref, at, readers, claims)       | The row for one message the operator sent: gists of its asks and claims, and what the message rests on (never its text).                                                                                                                                                                           |
| [`open_threads_view`](#acquaint.asks.open_threads_view)(rows, ref, \*[, registers])      | The ledger as a digest's "Open threads" lines for one conversation: each open row, anchored (a row kept in a register is open, and waits on whom, as its register says).                                                                                                                           |
| [`phase_of`](#acquaint.asks.phase_of)(row)                                      | The row's phase: its own, or the one its state reads as (`None` for a superseded row).                                                                                                                                                                                                             |
| [`project_ask`](#acquaint.asks.project_ask)(row)                                   | The fields of an ask row a pack may print, and nothing else (what is checked is what is shown).                                                                                                                                                                                                    |
| [`project_statement`](#acquaint.asks.project_statement)(row)                             | The fields of a register row a brief or pack may print, and nothing else (what is checked is what is shown).                                                                                                                                                                                       |
| [`read_asks`](#acquaint.asks.read_asks)(entity)                                  | Every row of the entity's `asks.yaml`, malformed ones included (empty when the file is missing); raises on a file that does not parse.                                                                                                                                                             |
| [`read_said`](#acquaint.asks.read_said)(entity)                                  | Every row of the entity's `said.yaml`, malformed ones included; raises on a file that does not parse.                                                                                                                                                                                              |
| [`said_to`](#acquaint.asks.said_to)(store, entity[, rows])                     | The statements whose readers include `entity` (a reader resolved to its record: by id, handle, address or key), or that are stored on it.                                                                                                                                                          |
| [`settle_ask`](#acquaint.asks.settle_ask)(row, \*, state, anchor[, rows, ...])    | Change a row's state and keep the old one in `history`.                                                                                                                                                                                                                                            |
| [`store_said`](#acquaint.asks.store_said)(store, \*[, unreadable])                | Every well-formed statement of every record of `store`, oldest first.                                                                                                                                                                                                                              |
| [`update_rows`](#acquaint.asks.update_rows)(entity, file, change)                  | Change `file` (`asks.yaml` or `said.yaml`) of `entity` safely against other writers.                                                                                                                                                                                                               |
| [`whose_move`](#acquaint.asks.whose_move)(row)                                    | Who holds the next move, from the phase: the one asked (`requested`), the asker (`countered`), the performer (`promised`), the customer (`delivered`, to declare it satisfied), or `nobody` once it ended.                                                                                         |
| [`within_audience`](#acquaint.asks.within_audience)(store, rows, context, \*, ...)     | `(shown, left_out)`: the rows (as `project(row)`, an explicit allowlist of fields) a drafter writing for this audience may be handed.                                                                                                                                                              |
| `write_asks`(entity, rows)                                                                          |                                                                                                                                                                                                                                                                                                    |
| `write_said`(entity, rows)                                                                          |                                                                                                                                                                                                                                                                                                    |

### Classes

| [`SentRecords`](#acquaint.asks.SentRecords)([records, unreadable])   | Sent records, and the names of those that could not be read (`unreadable`; a slice or a copy is a plain list, without them).   |
|---------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------|

### acquaint.asks.ASK_PHASES *= ('requested', 'countered', 'promised', 'delivered', 'satisfied', 'declined', 'withdrawn', 'reneged', 'lapsed')*

The steps of a conversation for action, the open ones first.

### acquaint.asks.DATE_BASES *= ('stated', 'inferred')*

said in a message, or inferred by whoever wrote the row.

* **Type:**
  How a due date is known

### acquaint.asks.DFLT_STALE_DAYS *= 14*

A row nobody re-checked for this many days is stale (see [`ask_problems()`](#acquaint.asks.ask_problems)).

### acquaint.asks.INBOUND_SOURCE *= 'correspond-in:'*

What a row opened from a message someone sent the operator names as its `source`.

### acquaint.asks.MAX_WORDS *= 25*

more words, characters or claims than these is refused.

* **Type:**
  An ask or a claim is a gist, not a message

### acquaint.asks.MIN_CASES *= 30*

The fewest labelled cases a precision is believed on.

### acquaint.asks.MIN_PRECISION *= 0.9*

The precision a detector must reach on the cases before it writes a row.

### acquaint.asks.OPERATOR *= 'me'*

How the operator is written in `from`, `to`, `next` and `readers` (any case is read as this).

### acquaint.asks.PHASE_STATE *= {'countered': 'open', 'declined': 'declined', 'delivered': 'open', 'lapsed': 'withdrawn', 'promised': 'open', 'reneged': 'withdrawn', 'requested': 'open', 'satisfied': 'answered', 'withdrawn': 'withdrawn'}*

The state each phase reads as, for a reader that knows only `state`.

### *class* acquaint.asks.SentRecords(records=(), `*`, unreadable=())

Bases: [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

Sent records, and the names of those that could not be read (`unreadable`; a slice or a copy is a plain list, without them).

### acquaint.asks.ask_problems(entity, `*`, today=None, stale_days=14)

`(severity, file, rule, message)` for the ledger and the digests it should agree with.

Errors: a file that does not parse, a malformed or duplicate row, an unknown state or
kind, a closed row without an anchor. Warnings (the staleness the digests alone cannot
show): a digest holding items newer than its watermark; an open row whose last re-check
(the anchor of its last history entry) is over `stale_days` days old; an open row whose
exchange (the same `thread`) was answered or declined in another conversation; a
digest of a conversation with open rows that was last checked over `stale_days` ago.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.asks.ask_view(row, `*`, now=None, registers=None)

What is computed about a row and never stored: its phase, whose move it is, and
which date it is past (`overdue`: `respond_by` while nobody answered, `complete_by`
until it is delivered; `None` when neither).

A row kept in a register takes its phase from there (`registers`, see
[`read_register()`](#acquaint.asks.read_register)), and the view says what the register said under `register`;
one nobody can read has phase `None`, move `unknown` and no `overdue`.

```pycon
>>> row = new_ask([], sender="me", to="ada", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send it", respond_by="2026-11-05")
>>> ask_view(row, now="2026-11-06T09:00:00+01:00")["overdue"]
'respond_by'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.asks_from_inbound(items, \*, resolve, detect=<function detect_request>, own_addresses=())

`(proposals, unresolved, skipped)` for messages people sent the operator (correspond work items, or messages).

A message whose text `detect` finds a request in becomes a proposed `request` row
from its author, waiting on the operator, anchored at the message, its `source` the
message (`correspond-in:<conversation ref>#<message id>`). The row’s `ask` is a
gist that holds none of the sender’s words (the message stays where it is, named by
`source`), and messages in a shared space (`SHARED_KINDS`: an issue, a workspace;
a conversation correspond says is `audience: group`; an email with others on To or Cc)
open none. A request opens a row only when it was said to the operator alone
(`message_audience()`: correspond’s `audience: one`, a one-to-one kind, or an
email to the operator’s recorded address, `own_addresses`, and nobody else); one
nobody can place, or to several people, is listed in `skipped`. The author’s handle (correspond’s `address`, `<channel>:<handle or id>`)
is linked to a person by `resolve`; one nobody owns
is returned in `unresolved`, never guessed. The operator’s own messages and bots’
are skipped silently; one that cannot make a row is listed in `skipped`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.asks.asks_from_sent(records, `*`, resolve, skipped=None)

`(proposals, unresolved)` for correspond’s sent records that expect a reply.

One proposal per recipient `resolve` links to a record (`resolve(handle)` is its id,
or `None`): the record’s id and the keywords of [`new_ask()`](#acquaint.asks.new_ask) for a `request` from
the operator, waiting on that person, anchored at the send, its `source` the outbound
record. correspond knows no people: the link from a handle to a person is made here, and
a handle nobody owns is returned in `unresolved` rather than guessed.

A record’s `promises` (`[{"gist", "complete_by"}]`: what the operator promised in the
message, as correspond’s outbound rulebook found it) open one `promise` row each, from
the operator to each recipient, its `complete_by` inferred from the message, its
`source` `correspond:<id>/promise<n>`; they need no `expects_reply`.

A record that should open a row and cannot (`_unusable()`) is passed over, and so is a
damaged part of one whose other parts open theirs (a promise without a gist, a recipient
that is no text, listed in `unresolved` too). Neither stops the others; pass a list as `skipped` to have each named
in it, with the reason.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.asks.cached_registers(registers)

The same readers, each answering a code once: a listing, its views and its digest
lines read a register once per ask, however many times they ask (wrapping twice is
harmless). An error is not cached.

```pycon
>>> calls = []
>>> regs = cached_registers({"r": lambda code: calls.append(code) or "promised"})
>>> regs["r"]("A"), regs["r"]("A"), calls
('promised', 'promised', ['A'])
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.asks.configured_registers(path=None)

The register readers the config names (`[registers]` in config.toml: `<name> = "module:attr"`), imported when first called; one that does not import raises when read, so the row says why.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### acquaint.asks.confirm_ask(row, `*`, anchor, recorded=None)

Turn an agent’s proposed row into a confirmed one; `anchor` is the message the round read.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.correct_said(row, `*`, note, anchor, recorded=None)

Record that a statement turned out wrong or was withdrawn: appended to `corrections`; the row itself is never rewritten.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.detect_request(text)

The sentence of `text` that asks the reader to do something, or `None`: precision first.

A sentence asks when it says `can/could/would/will you`, starts with `please` or
`merci de`, or says `I need you to`, `would you mind` and the like (English and
French), and is not a courtesy (`please find attached`, `let me know if you have any
questions`) or a report of someone else’s ask. Quoted text is not read.

```pycon
>>> detect_request("Hi Ada,\n\nCould you send the slides?\n\nThanks")
'Could you send the slides?'
>>> detect_request("Please find attached the minutes.") is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.asks.find_row(rows, row_id, what='row')

The row called `row_id` (ids compare as text); raises, listing the ids, when there is none.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.ledger_lock(entity, file, `*`, timeout=10.0, stale=None)

Hold the exclusive right to change `file` (`asks.yaml`, `log`, `digests`) of `entity`.

On disk: an operating-system lock (`flock`, `msvcrt.locking` on Windows) on a
hidden file beside the data (`.<file>.lock`), retried for `timeout` seconds. The
system drops it when its holder ends, whatever the way, so no lock is ever stale and
none is ever broken from under a live writer (`stale` is ignored: kept so callers of
the first version still work). In memory (a `dict` store): a process lock. Read,
change and write the file inside it, or two writers can pick the same id or lose
each other’s row (see [`acquaint.asks.update_rows()`](#acquaint.asks.update_rows)). It is not re-entrant: a
holder that takes it again waits for itself, then fails.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`None`](https://docs.python.org/3/builtins/constants.html#None)]

### acquaint.asks.list_asks(rows, `*`, on=None, open_only=False, ref=None, thread=None, registers=None)

The well-formed rows, oldest ask first (by time, not by text); `on="me"` keeps the open ones waiting on the operator, `on="them"` the open ones waiting on someone else.

`open_only` hides settled rows; `ref` or `thread` narrows to one conversation or exchange.
A row kept in a register is open, and waits on whoever its phase gives the move to,
as its register says (`registers`, [`read_register()`](#acquaint.asks.read_register), each code read once per
listing), and the listed copy’s `next` says so; with no reader for it, it is listed
as stored.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.list_said(rows, `*`, to=None, rests_on=None, since=None)

The well-formed statements, oldest first; only those to one reader, resting on one reference (exact, or a prefix such as `issue:owner/repo`), or since a time.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.mentions(terms, \*texts)

Whether any of `texts` (strings, or lists of strings) names one of `terms`, ignoring case, accents, hyphens and underscores.

A term of four characters or more matches anywhere in a text (failing closed); a shorter one only as a whole word.

```pycon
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
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### acquaint.asks.migrate_asks(rows)

Give every well-formed row without a phase the one its state reads as; how many changed.

The expand step: readers that know only `state` are untouched (the phase sits beside
it). A superseded row keeps no phase.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### acquaint.asks.move_ask(row, `*`, phase, anchor, by, note=None, recorded=None)

Move a row to its next `phase`, with the `anchor` of the message (or the moment)
that moved it and who moved it (`by`: a party, `me` for the operator, or `timer`).

Refused: a proposal; a superseded row; a step the conversation does not take (a closed
ask reopens with `settle_ask(state="open")`); `withdrawn` or `lapsed` by anyone but
the operator (only the operator ends an ask unsatisfied); `satisfied` by anyone but the
one the ask serves, except a question a `timer` closes after its grace period (undone by
reopening it). `state` and `next` follow the phase; the old ones stay in `history`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.new_ask(rows, `*`, sender, to, ref, at, ask, kind='request', next_move=None, thread=None, proposed=False, recorded=None, phase=None, respond_by=None, complete_by=None, source=None, register=None)

The new open row for an ask made at `at` in conversation `ref` (it is not added to `rows`).

`kind` decides who holds the next move: the one asked (request, question, offer) or
the one who promised; `next_move` overrides it. `proposed` marks an agent’s row.
`phase` is where it starts (`requested`, or `promised` for a promise; an open phase
only); `respond_by` and `complete_by` are the dates a message stated (or a mapping
`{date, basis: inferred}`); `source` names what opened the row (a correspond outbound
record, say), so the same source never opens it twice. `register` (`<name>:<code>`)
says the ask was filed in a register that keeps its state: the row is then never
settled or moved here, and its phase is read from the register ([`read_register()`](#acquaint.asks.read_register)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.new_said(rows, `*`, ref, at, readers, claims, rests_on=(), recorded=None, sendlog=None)

The row for one message the operator sent: gists of its asks and claims, and what the message rests on (never its text).

`sendlog` is the key of correspond’s record of the send, so each fact about a send
(its recipients, its time, its fingerprint) has one store.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.open_threads_view(rows, ref, `*`, registers=None)

The ledger as a digest’s “Open threads” lines for one conversation: each open row, anchored
(a row kept in a register is open, and waits on whom, as its register says).

```pycon
>>> row = new_ask([], sender="me", to="ada-lovelace", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send the numbers")
>>> open_threads_view([row], "slack:x")
['- Send the numbers: waiting on ada-lovelace [at: 2026-11-03T10:15:00+01:00] (a1)']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.asks.phase_of(row)

The row’s phase: its own, or the one its state reads as (`None` for a superseded row).

While rows written by readers that know only `state` are about, `state` wins: a
phase that reads as another state (the row was settled by an older version, or by
hand) gives way to the one its state reads as.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.asks.project_ask(row)

The fields of an ask row a pack may print, and nothing else (what is checked is what is shown).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.project_statement(row)

The fields of a register row a brief or pack may print, and nothing else (what is checked is what is shown).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.propose_from_inbound(store, items, \*, resolve, detect=<function detect_request>, cases=None, min_precision=0.9, write=False, own_addresses=())

Open a proposed `request` row, waiting on the operator, for each message in `items` that asks them something ([`asks_from_inbound()`](#acquaint.asks.asks_from_inbound)).

The detector is scored on labelled `cases` first ([`request_cases()`](#acquaint.asks.request_cases), the shipped
ones by default): with `write`, nothing is written unless it reaches `min_precision`
on at least [`MIN_CASES`](#acquaint.asks.MIN_CASES) cases (people agree on what is a request only so far, so a
detector is trusted for precision, not recall). A message already turned into a row is
not opened again. The result says what was (or would be) added, and the `score`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.propose_from_sent(store, `*`, resolve, read=None, since=None, write=False)

Open a proposed `request` row (an awaited reply) for each sent message that expects
one, on the record of each recipient: [`asks_from_sent()`](#acquaint.asks.asks_from_sent) over `read(since=since)`
(correspond’s records by default). A row whose source already opened one is not opened
again. Nothing is written unless `write`; the result lists what was (or would be) added.
`unreadable` is there when `read` names records it could not read: no row is opened
for them (see [`SentRecords`](#acquaint.asks.SentRecords)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.read_asks(entity)

Every row of the entity’s `asks.yaml`, malformed ones included (empty when the file is missing); raises on a file that does not parse.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.read_correspond_sent(since=None)

The default reader for [`propose_from_sent()`](#acquaint.asks.propose_from_sent): correspond’s outbound records that
were sent (`correspond drafts --state sent`); [`asks_from_sent()`](#acquaint.asks.asks_from_sent) keeps those that
expect a reply or carry promises. The damaged records are named in `unreadable`,
whatever their state and time: correspond names them before it filters (an older one
names none).

* **Return type:**
  [`SentRecords`](#acquaint.asks.SentRecords)

### acquaint.asks.read_register(row, registers)

What the register a row names says of its ask: `{"name", "code", "phase", "error"}`.

`registers` maps a register’s name to a reader: `reader(code)` returns the ask’s
phase (one of [`ASK_PHASES`](#acquaint.asks.ASK_PHASES)) or its state (one of `ASK_STATES`, read as its
phase). The ledger never copies it: a register nobody can read gives `phase` `None`
and says why in `error`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.read_said(entity)

Every row of the entity’s `said.yaml`, malformed ones included; raises on a file that does not parse.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.registers_for(rows)

The configured register readers, each answering a code once, when a row is kept in
a register; else `None`. The config is read only then, and one that cannot be read
gives no readers (each such row then says so), so it never hides a ledger.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.asks.request_cases(cases=None)

The labelled cases a detector is scored on: `cases` (a list of `{text, request}`, or a YAML file holding `cases:`), else the shipped ones.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.said_to(store, entity, rows=None)

The statements whose readers include `entity` (a reader resolved to its record: by id, handle, address or key), or that are stored on it.

`rows` are the register already read ([`store_said()`](#acquaint.asks.store_said)); omit to read it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.score_detector(detect, cases)

How `detect` does on labelled `cases`: `{cases, tp, fp, fn, tn, precision, recall}` (precision `None` when it found nothing).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.settle_ask(row, `*`, state, anchor, rows=(), next_move=None, note=None, replaced_by=None, recorded=None)

Change a row’s state and keep the old one in `history`. `open` again is a re-check (or a reopening).

Refused: no `anchor` (the message that shows the change); a row that is still a
proposal, except to reject it (`withdrawn`: the row stays, so whatever proposed it
does not propose it again); `superseded` without `replaced_by`, the id of another row of `rows`
(and `replaced_by` with any other state). A row reopened waits on whoever its kind
says (`next_move` overrides). The ask’s own text and times never change.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.store_said(store, `*`, unreadable=None)

Every well-formed statement of every record of `store`, oldest first.

The register is one query across the store, wherever each message was recorded: a
message to a group is stored once, on any record (by convention the operator’s own),
and found by its readers. Each row says where it is held (`stored_on`) and which record
each reader is (`reader_keys`, `None` for a reader no record answers to). A record
whose file does not parse is skipped, and its key is appended to `unreadable` when given
(`lint` reports it as well): a caller that shows the register must say so.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.update_rows(entity, file, change)

Change `file` (`asks.yaml` or `said.yaml`) of `entity` safely against other writers.

Under [`ledger_lock()`](#acquaint.asks.ledger_lock), the rows are read, `change(rows)` returns `(new_rows,
result)` (pick ids from `rows` inside it: they are current), the rows are written
whole, and `result` is returned. Nothing is written when `change` raises.

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)

### acquaint.asks.whose_move(row)

Who holds the next move, from the phase: the one asked (`requested`), the asker
(`countered`), the performer (`promised`), the customer (`delivered`, to declare
it satisfied), or `nobody` once it ended.

```pycon
>>> row = {"kind": "request", "from": "me", "to": "ada-lovelace", "state": "open", "phase": "delivered"}
>>> whose_move(row), whose_move({**row, "phase": "promised"})
('me', 'ada-lovelace')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### acquaint.asks.within_audience(store, rows, context, `*`, readers_of, project)

`(shown, left_out)`: the rows (as `project(row)`, an explicit allowlist of fields) a drafter writing for this audience may be handed.

A row is shown only if (1) the audience is complete (a named list of everyone who
will read it) and **everyone in the audience was a reader of the row**: the row was told
to all of them already, so nobody learns it from the draft. A row told to fewer people,
or to people who are not all resolvable to records, or with no reader, is left out; the
conversation it was said in does not count (a thread gains readers, a mailbox is
everyone’s). And (2) nothing it shows names a record the ceiling says not to identify
or carries a label or seal tag. The caller counts what is left out.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`int`](https://docs.python.org/3/builtins/functions.html#int)]
