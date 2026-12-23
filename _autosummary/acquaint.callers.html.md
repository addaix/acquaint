# acquaint.callers

Caller mode: when a request comes from a caller that may see only some records, the answer is filtered too.

A caller is somebody else’s program, usually an assistant outside this machine, reached
through a gate the operator runs. The gate names it, with `$ACQUAINT_CALLER` or a leading
`acquaint --caller NAME`, and from then on every tool answers under that name. What it may
see is data: a list of exact record ids in `callers.toml`, beside `config.toml` (outside
the shared data root, so a commit there cannot widen it), read at each call:

```default
[callers.outside-assistant]
records = ["person:ada-lovelace", "project:loom"]
```

**Refuse, never fall back.** An unknown caller, a missing or malformed file, one that
somebody else owns or can write (or whose folder they can), an empty list, an entry that is
not an exact id, a record of the store that cannot be read, that has no entry file, or whose
name YAML does not read as text, or with a file nobody reads: each refuses the call, and each
is an error of `acquaint lint` (`acquaint.lint.naming_problems()`, one list for both).
So does a store that keeps changing while it is read. Only [`CALLER_TOOLS`](#acquaint.callers.CALLER_TOOLS) answer, with only the arguments listed
there; a tool added later refuses until it is listed.

**How it is filtered.** The store is copied into memory once, and that copy is what is
checked and used. The tools run on a [`caller_view()`](#acquaint.callers.caller_view) of it: a store that holds the allowed
records only, already cleaned. So a record off the
list and one that does not exist are the same thing to every lookup, suggestion and error. A
record on the list whose label is `red` (an unknown label reads as red) or that is
`sealed_from` anyone is left out as well: those are the markers the operator has for “do
not disclose”, and the list does not override them.

In an allowed record, an item goes, whole, when it names a record that is not allowed, in
any of the ways [`acquaint.redact`](acquaint.redact.html.md#module-acquaint.redact) reads (one word of a name is enough, wherever the name
is kept: `name_keys` in `callers.yaml`, and any field nobody listed); when it refers to a record by id that is not
allowed or does not exist; when it holds an email address or an `@handle` that belongs to
no allowed record; or when it carries a label other than `clear`, or a seal, as a tag or as
a field of a page, a link, an identity, a rule or a log entry. What
stood under it (nested bullets, a section, the list it introduced) goes with it. Facts are
shown at `clear` only. Trust, contributor levels, asks, statements, digests, sources, paths
and unknown frontmatter are never shown. The answer carries one number, `not_shown`.

**What a caller writes** is text of a program nobody checked. Patterns refuse the plain cases
([`doubtful_text()`](#acquaint.callers.doubtful_text)) and cannot close this. What does is where it goes: never read back to a
caller, never among the operator’s observations, but quoted in a section of its own of their
brief, and only so many per caller and per record until the operator reviews them.

**What it cannot catch**: a person who has no record, a nickname nobody recorded, a
misspelling, a name spelled out in another alphabet, half of a name in a script without spaces
(Chinese, Japanese), one of the commonest words used as a
name without its capital (`will`), a plain word of an org’s or a project’s name without its
capital (`principles`), an indirect description (“the client from the north”).
Those need the operator: tag the line `[label: red]`. In somebody’s own record, their first
name is theirs, even if a hidden record shares it. An allowed record’s own name and id are always shown. And a
caller that can run code or read files here is not held by any of this.

Why every doubtful case hides: `error_costs` in `acquaint/data/callers.yaml`.

```pycon
>>> doubtful_text("prefers a call before noon"), doubtful_text("write to ada@example.org")
(None, 'an address or a handle')
```

### Module Attributes

| [`CALLER_TOOLS`](#acquaint.callers.CALLER_TOOLS)   | The tools that answer a caller, and the arguments each takes from one.   |
|-----------------------------------------------------------------|--------------------------------------------------------------------------|

### Functions

| [`caller_name`](#acquaint.callers.caller_name)()                            | The caller every tool answers now, or `None`: the operator.                                                                                            |
|-------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`caller_view`](#acquaint.callers.caller_view)(store, records, \*[, today]) | The store as seen by someone who may see only `records` (exact references): a new store in memory, never written back.                                 |
| [`calling_as`](#acquaint.callers.calling_as)(name)                         | Answer as `name` inside the `with` block; refused when the environment already names another caller.                                                   |
| [`doubtful_text`](#acquaint.callers.doubtful_text)(text)                      | What in `text` an outside caller may not have recorded, or `None`: patterns tuned to refuse when in doubt.                                             |
| [`for_callers`](#acquaint.callers.for_callers)(tools)                       | The tools a caller may use, each with only the arguments a caller may give: what a surface offers in caller mode.                                      |
| [`guarded`](#acquaint.callers.guarded)(tool)                            | The tool, answering a caller only as [`CALLER_TOOLS`](#acquaint.callers.CALLER_TOOLS) allows, and the operator exactly as before.         |
| [`hiding_words`](#acquaint.callers.hiding_words)(store)                      | The words of names that would hide the most lines, for the operator to know before listing records: `[{"word", "lines", "records"}]`, the worst first. |
| [`read_caller`](#acquaint.callers.read_caller)([name])                      | The caller called `name` (default: the one asking now), from the operator's `callers.toml`; anything short of a usable entry raises.                   |
| [`visible_store`](#acquaint.callers.visible_store)(data_dir)                  | The store a tool must read now: the caller's view, or `None` when nobody but the operator is asking.                                                   |

### Classes

| [`Caller`](#acquaint.callers.Caller)(name, records)   | A caller and the exact references (`person:ada-lovelace`) of the records it may see.   |
|--------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`View`](#acquaint.callers.View)(store, not_shown)  | A store of what one caller may see, and how many items of each record were left out.   |

### Exceptions

| [`CallerError`](#acquaint.callers.CallerError)   | A refusal in caller mode.   |
|----------------------------------------------------------------|-----------------------------|

### acquaint.callers.CALLER_TOOLS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), ...]]* *= {'brief': ('person', 'purpose', 'project'), 'remember': ('entity', 'text'), 'who': ('name', 'field', 'brief')}*

The tools that answer a caller, and the arguments each takes from one. Nothing else does.

### *class* acquaint.callers.Caller(name, records)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A caller and the exact references (`person:ada-lovelace`) of the records it may see.

### *exception* acquaint.callers.CallerError

Bases: [`AcquaintError`](acquaint.store.html.md#acquaint.store.AcquaintError)

A refusal in caller mode. Its message is fixed text: it never repeats what was asked, a path or a name.

### *class* acquaint.callers.View(store, not_shown)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A store of what one caller may see, and how many items of each record were left out.

### acquaint.callers.caller_name()

The caller every tool answers now, or `None`: the operator. A variable that is set but empty is a caller nobody listed, not the operator.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.callers.caller_view(store, records, `*`, today=None)

The store as seen by someone who may see only `records` (exact references): a new store in memory, never written back.

* **Return type:**
  [`View`](#acquaint.callers.View)

### acquaint.callers.calling_as(name)

Answer as `name` inside the `with` block; refused when the environment already names another caller.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`None`](https://docs.python.org/3/builtins/constants.html#None)]

### acquaint.callers.doubtful_text(text)

What in `text` an outside caller may not have recorded, or `None`: patterns tuned to refuse when in doubt.

They stop the plain cases only. What holds for the rest is that a caller’s note is kept
apart, quoted and marked unverified wherever the operator’s agents read it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.callers.for_callers(tools)

The tools a caller may use, each with only the arguments a caller may give: what a surface offers in caller mode.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)]

### acquaint.callers.guarded(tool)

The tool, answering a caller only as [`CALLER_TOOLS`](#acquaint.callers.CALLER_TOOLS) allows, and the operator exactly as before.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)

### acquaint.callers.hiding_words(store)

The words of names that would hide the most lines, for the operator to know before listing records: `[{"word", "lines", "records"}]`, the worst first.

`lines` counts the lines of the other records that have the word, all of which go when
`records` are not on a caller’s list. Empty when no caller is set up, or when the store
cannot be read in full (lint says why).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### acquaint.callers.read_caller(name=None)

The caller called `name` (default: the one asking now), from the operator’s `callers.toml`; anything short of a usable entry raises.

* **Return type:**
  [`Caller`](#acquaint.callers.Caller)

### acquaint.callers.visible_store(data_dir)

The store a tool must read now: the caller’s view, or `None` when nobody but the operator is asking.

* **Return type:**
  [`Store`](acquaint.store.html.md#acquaint.store.Store) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
