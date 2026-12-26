# acquaint.locks

One writer at a time, and never half a file: the lock and the write that the files of a record share.

A file that is read, changed and written back (the asks ledger, a digest, the recorded
identities) loses a row when two writers do it at once, and is seen half written by
whoever reads it meanwhile. [`ledger_lock()`](#acquaint.locks.ledger_lock) gives the first the right to change it,
and [`write_whole()`](#acquaint.locks.write_whole) puts the new text in place in one step.

```pycon
>>> from acquaint.store import Store
>>> entity = Store(files={"people/ada/PROFILE.md": "---\nname: Ada\n---\n"})["people/ada"]
>>> with ledger_lock(entity, "asks.yaml"):
...     write_whole(entity, "asks.yaml", "asks: []\n")
>>> entity["asks.yaml"]
'asks: []\n'
```

### Module Attributes

| [`DFLT_LOCK_TIMEOUT`](#acquaint.locks.DFLT_LOCK_TIMEOUT)   | How long a writer waits for the file's lock (a write takes milliseconds).   |
|----------------------------------------------------------------------|-----------------------------------------------------------------------------|

### Functions

| [`ledger_lock`](#acquaint.locks.ledger_lock)(entity, file, \*[, timeout, stale])   | Hold the exclusive right to change `file` (`asks.yaml`, `log`, `digests`) of `entity`.                                                          |
|----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| [`write_whole`](#acquaint.locks.write_whole)(entity, file, text)                   | Write a file whole: on disk through a temporary file and a rename, so a reader never sees half of it and a write that fails leaves the old one. |

### Exceptions

| [`LockTimeout`](#acquaint.locks.LockTimeout)   | Someone else kept the lock for as long as this writer waited.   |
|----------------------------------------------------------------|-----------------------------------------------------------------|

### acquaint.locks.DFLT_LOCK_TIMEOUT *= 10.0*

How long a writer waits for the file’s lock (a write takes milliseconds).

### *exception* acquaint.locks.LockTimeout

Bases: [`AcquaintError`](acquaint.store.html.md#acquaint.store.AcquaintError)

Someone else kept the lock for as long as this writer waited.

### acquaint.locks.ledger_lock(entity, file, `*`, timeout=10.0, stale=None)

Hold the exclusive right to change `file` (`asks.yaml`, `log`, `digests`) of `entity`.

On disk: an operating-system lock (`flock`, `msvcrt.locking` on Windows) on a
hidden file beside the data (`.<file>.lock`), retried for `timeout` seconds. The
system drops it when its holder ends, whatever the way, so no lock is ever stale and
none is ever broken from under a live writer (`stale` is ignored: kept so callers of
the first version still work). In memory (a `dict` store): a process lock. Read,
change and write the file inside it, or two writers can pick the same id or lose
each other’s row (see [`acquaint.asks.update_rows()`](acquaint.asks.html.md#acquaint.asks.update_rows)). It is not re-entrant: a
holder that takes it again waits for itself, then fails.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`None`](https://docs.python.org/3/builtins/constants.html#None)]

### acquaint.locks.write_whole(entity, file, text)

Write a file whole: on disk through a temporary file and a rename, so a reader never sees half of it and a write that fails leaves the old one.

The record must be there: one that was forgotten or renamed meanwhile does not come
back with this file alone (`AcquaintError`).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
