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
  next: ada-lovelace                # who holds the next move
  thread: q4-numbers                # optional: one exchange that spans conversations
  proposed: true                    # an agent's proposal until a round confirms it
  history:                          # append-only: the row's state is its last entry
  - {state: open, anchor: '2026-11-03T10:15:00+01:00', recorded: '2026-11-04'}
```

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

| [`OPERATOR`](#acquaint.asks.OPERATOR)          | How the operator is written in `from`, `to`, `next` and `readers` (any case is read as this).                                                  |
|--------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| [`MAX_WORDS`](#acquaint.asks.MAX_WORDS)         | more words, characters or claims than these is refused.                                                                                        |
| [`DFLT_STALE_DAYS`](#acquaint.asks.DFLT_STALE_DAYS)   | A row nobody re-checked for this many days is stale (see [`ask_problems()`](#acquaint.asks.ask_problems)).                     |
| [`DFLT_LOCK_TIMEOUT`](#acquaint.asks.DFLT_LOCK_TIMEOUT) | How long a writer waits for the file's lock, and after how long a lock left behind by a crashed writer is broken (a write takes milliseconds). |

### Functions

| [`ask_problems`](#acquaint.asks.ask_problems)(entity, \*[, today, stale_days])      | `(severity, file, rule, message)` for the ledger and the digests it should agree with.                                                                                   |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`confirm_ask`](#acquaint.asks.confirm_ask)(row, \*, anchor[, recorded])           | Turn an agent's proposed row into a confirmed one; `anchor` is the message the round read.                                                                               |
| [`correct_said`](#acquaint.asks.correct_said)(row, \*, note, anchor[, recorded])    | Record that a statement turned out wrong or was withdrawn: appended to `corrections`; the row itself is never rewritten.                                                 |
| [`find_row`](#acquaint.asks.find_row)(rows, row_id[, what])                     | The row called `row_id` (ids compare as text); raises, listing the ids, when there is none.                                                                              |
| [`ledger_lock`](#acquaint.asks.ledger_lock)(entity, file, \*[, timeout, stale])    | Hold the exclusive right to change `file` (`asks.yaml`, `said.yaml`) of `entity`.                                                                                        |
| [`list_asks`](#acquaint.asks.list_asks)(rows, \*[, on, open_only, ref, thread])  | The well-formed rows, oldest ask first (by time, not by text); `on="me"` keeps the open ones waiting on the operator, `on="them"` the open ones waiting on someone else. |
| [`list_said`](#acquaint.asks.list_said)(rows, \*[, to, rests_on, since])         | The well-formed statements, oldest first; only those to one reader, resting on one reference (exact, or a prefix such as `issue:owner/repo`), or since a time.           |
| [`mentions`](#acquaint.asks.mentions)(terms, \*texts)                           | Whether any of `texts` (strings, or lists of strings) names one of `terms`, ignoring case, accents, hyphens and underscores.                                             |
| [`new_ask`](#acquaint.asks.new_ask)(rows, \*, sender, to, ref, at, ask[, ...]) | The new open row for an ask made at `at` in conversation `ref` (it is not added to `rows`).                                                                              |
| [`new_said`](#acquaint.asks.new_said)(rows, \*, ref, at, readers, claims)       | The row for one message the operator sent: gists of its asks and claims, and what the message rests on (never its text).                                                 |
| [`open_threads_view`](#acquaint.asks.open_threads_view)(rows, ref)                       | The ledger as a digest's "Open threads" lines for one conversation: each open row, anchored.                                                                             |
| [`project_ask`](#acquaint.asks.project_ask)(row)                                   | The fields of an ask row a pack may print, and nothing else (what is checked is what is shown).                                                                          |
| [`project_statement`](#acquaint.asks.project_statement)(row)                             | The fields of a register row a brief or pack may print, and nothing else (what is checked is what is shown).                                                             |
| [`read_asks`](#acquaint.asks.read_asks)(entity)                                  | Every row of the entity's `asks.yaml`, malformed ones included (empty when the file is missing); raises on a file that does not parse.                                   |
| [`read_said`](#acquaint.asks.read_said)(entity)                                  | Every row of the entity's `said.yaml`, malformed ones included; raises on a file that does not parse.                                                                    |
| [`said_to`](#acquaint.asks.said_to)(store, entity[, rows])                     | The statements whose readers include `entity` (a reader resolved to its record: by id, handle, address or key), or that are stored on it.                                |
| [`settle_ask`](#acquaint.asks.settle_ask)(row, \*, state, anchor[, rows, ...])    | Change a row's state and keep the old one in `history`.                                                                                                                  |
| [`store_said`](#acquaint.asks.store_said)(store, \*[, unreadable])                | Every well-formed statement of every record of `store`, oldest first.                                                                                                    |
| [`update_rows`](#acquaint.asks.update_rows)(entity, file, change)                  | Change `file` (`asks.yaml` or `said.yaml`) of `entity` safely against other writers.                                                                                     |
| [`within_audience`](#acquaint.asks.within_audience)(store, rows, context, \*, ...)     | `(shown, left_out)`: the rows (as `project(row)`, an explicit allowlist of fields) a drafter writing for this audience may be handed.                                    |
| `write_asks`(entity, rows)                                                                          |                                                                                                                                                                          |
| `write_said`(entity, rows)                                                                          |                                                                                                                                                                          |

### acquaint.asks.DFLT_LOCK_TIMEOUT *= 10.0*

How long a writer waits for the file’s lock, and after how long a lock left behind by a
crashed writer is broken (a write takes milliseconds).

### acquaint.asks.DFLT_STALE_DAYS *= 14*

A row nobody re-checked for this many days is stale (see [`ask_problems()`](#acquaint.asks.ask_problems)).

### acquaint.asks.MAX_WORDS *= 25*

more words, characters or claims than these is refused.

* **Type:**
  An ask or a claim is a gist, not a message

### acquaint.asks.OPERATOR *= 'me'*

How the operator is written in `from`, `to`, `next` and `readers` (any case is read as this).

### acquaint.asks.ask_problems(entity, , today=None, stale_days=14)

`(severity, file, rule, message)` for the ledger and the digests it should agree with.

Errors: a file that does not parse, a malformed or duplicate row, an unknown state or
kind, a closed row without an anchor. Warnings (the staleness the digests alone cannot
show): a digest holding items newer than its watermark; an open row whose last re-check
(the anchor of its last history entry) is over `stale_days` days old; an open row whose
exchange (the same `thread`) was answered or declined in another conversation; a
digest of a conversation with open rows that was last checked over `stale_days` ago.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.asks.confirm_ask(row, , anchor, recorded=None)

Turn an agent’s proposed row into a confirmed one; `anchor` is the message the round read.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.correct_said(row, , note, anchor, recorded=None)

Record that a statement turned out wrong or was withdrawn: appended to `corrections`; the row itself is never rewritten.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.find_row(rows, row_id, what='row')

The row called `row_id` (ids compare as text); raises, listing the ids, when there is none.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.ledger_lock(entity, file, , timeout=10.0, stale=60.0)

Hold the exclusive right to change `file` (`asks.yaml`, `said.yaml`) of `entity`.

On disk: a lock file beside the data (`.<file>.lock`, created with `O_EXCL`, so it
works across processes and threads on every platform), retried for `timeout` seconds
and broken when older than `stale` seconds. In memory (a `dict` store): a process
lock. Read, change and write the file inside it, or two writers can pick the same id or
lose each other’s row (see [`update_rows()`](#acquaint.asks.update_rows)).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`None`](https://docs.python.org/3/builtins/constants.html#None)]

### acquaint.asks.list_asks(rows, , on=None, open_only=False, ref=None, thread=None)

The well-formed rows, oldest ask first (by time, not by text); `on="me"` keeps the open ones waiting on the operator, `on="them"` the open ones waiting on someone else.

`open_only` hides settled rows; `ref` or `thread` narrows to one conversation or exchange.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.list_said(rows, , to=None, rests_on=None, since=None)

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

### acquaint.asks.new_ask(rows, , sender, to, ref, at, ask, kind='request', next_move=None, thread=None, proposed=False, recorded=None)

The new open row for an ask made at `at` in conversation `ref` (it is not added to `rows`).

`kind` decides who holds the next move: the one asked (request, question, offer) or
the one who promised; `next_move` overrides it. `proposed` marks an agent’s row.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.new_said(rows, , ref, at, readers, claims, rests_on=(), recorded=None)

The row for one message the operator sent: gists of its asks and claims, and what the message rests on (never its text).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.open_threads_view(rows, ref)

The ledger as a digest’s “Open threads” lines for one conversation: each open row, anchored.

```pycon
>>> row = new_ask([], sender="me", to="ada-lovelace", ref="slack:x", at="2026-11-03T10:15:00+01:00", ask="Send the numbers")
>>> open_threads_view([row], "slack:x")
['- Send the numbers: waiting on ada-lovelace [at: 2026-11-03T10:15:00+01:00] (a1)']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.asks.project_ask(row)

The fields of an ask row a pack may print, and nothing else (what is checked is what is shown).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.project_statement(row)

The fields of a register row a brief or pack may print, and nothing else (what is checked is what is shown).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.read_asks(entity)

Every row of the entity’s `asks.yaml`, malformed ones included (empty when the file is missing); raises on a file that does not parse.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.read_said(entity)

Every row of the entity’s `said.yaml`, malformed ones included; raises on a file that does not parse.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.said_to(store, entity, rows=None)

The statements whose readers include `entity` (a reader resolved to its record: by id, handle, address or key), or that are stored on it.

`rows` are the register already read ([`store_said()`](#acquaint.asks.store_said)); omit to read it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.asks.settle_ask(row, , state, anchor, rows=(), next_move=None, note=None, replaced_by=None, recorded=None)

Change a row’s state and keep the old one in `history`. `open` again is a re-check (or a reopening).

Refused: no `anchor` (the message that shows the change); a row that is still a
proposal; `superseded` without `replaced_by`, the id of another row of `rows`
(and `replaced_by` with any other state). A row reopened waits on whoever its kind
says (`next_move` overrides). The ask’s own text and times never change.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.asks.store_said(store, , unreadable=None)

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

### acquaint.asks.within_audience(store, rows, context, , readers_of, project)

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
