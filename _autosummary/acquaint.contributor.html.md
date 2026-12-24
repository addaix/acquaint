# acquaint.contributor

How far a person’s contributions are known: one level the operator set, read by handle.

A tool that triages issues and pull requests from outside asks this of an author’s handle
(`github:octocat`). The level says how a triage may weigh an item; it lowers no check: a
screen for hostile input runs on a trusted person’s contribution as on a stranger’s.

It is not a disclosure tier ([`acquaint.trust`](acquaint.trust.html.md#module-acquaint.trust)): what somebody may be *told* and how
their *contributions* are weighed are set apart, and neither changes the other.

`contributor.yaml` beside a person’s entry file, written by `acquaint trust-set` only:

```default
trust: trusted            # or known; no file: unknown
covers: [github:octocat]  # their usable handles when it was set
recorded: '2026-01-31'
source: operator
```

`covers` is the guard. Handles are recorded by agents too, so one added after the
operator set the level does not inherit it: it reads as unknown until the operator sets
the level again and sees it in the list. That holds for a handle that was covered, was
removed or made inactive, and is recorded again (a freed login can have a new owner):
recording it takes it off the list ([`uncover()`](#acquaint.contributor.uncover)). Anything unreadable or unsourced is
unknown.

```pycon
>>> text = "trust: trusted\ncovers: [github:octocat]\nsource: operator\n"
>>> read_level(text), read_level(text)["covers"]
({'level': 'trusted', 'covers': ['github:octocat'], 'recorded': None, 'problem': None}, ['github:octocat'])
>>> read_level("trust: admin\nsource: operator\n")["problem"]
"trust is 'admin'; use one of trusted, known"
```

### Module Attributes

| [`LEVELS`](#acquaint.contributor.LEVELS)   | What the operator can say, most known first.   |
|-----------------------------------------------------------|------------------------------------------------|
| [`UNKNOWN`](#acquaint.contributor.UNKNOWN)  | The level of anyone else.                      |

### Functions

| [`covered`](#acquaint.contributor.covered)(found, platform, value)                 | Whether the level `found` ([`read_level()`](#acquaint.contributor.read_level)) was set for this handle.                                                                       |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`handles_of`](#acquaint.contributor.handles_of)(entity)                              | The person's usable handles (`platform:value`, as they are compared), each once.                                                                                                         |
| [`read_level`](#acquaint.contributor.read_level)(text)                                | `{level, covers, recorded, problem}` of a `contributor.yaml`; [`UNKNOWN`](#acquaint.contributor.UNKNOWN) with the `problem` when it does not say a level the operator set. |
| [`set_level`](#acquaint.contributor.set_level)(store, key, level, \*[, today])       | Write `level` for the person at `key`, for the usable handles they have now; [`UNKNOWN`](#acquaint.contributor.UNKNOWN) removes it.                                        |
| [`uncover`](#acquaint.contributor.uncover)(entity, platform, value)                | Take a handle off the list the person's level was set for, as it is recorded (again).                                                                                                    |
| [`unread_identities`](#acquaint.contributor.unread_identities)(entity, \*[, lost_only, ...]) | What of an entity's `identities.yaml` cannot be read: handles may be missing, or read wrong.                                                                                             |
| [`unseen_identities`](#acquaint.contributor.unseen_identities)(store, \*[, value, platform]) | What is wrong with each file of handles that is not a record's: whoever it is about is an owner nobody sees.                                                                             |

### acquaint.contributor.LEVELS *= ('trusted', 'known')*

What the operator can say, most known first.

### acquaint.contributor.UNKNOWN *= 'unknown'*

The level of anyone else. Setting it takes the level away.

### acquaint.contributor.covered(found, platform, value)

Whether the level `found` ([`read_level()`](#acquaint.contributor.read_level)) was set for this handle.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### acquaint.contributor.handles_of(entity)

The person’s usable handles (`platform:value`, as they are compared), each once.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.contributor.read_level(text)

`{level, covers, recorded, problem}` of a `contributor.yaml`; [`UNKNOWN`](#acquaint.contributor.UNKNOWN) with
the `problem` when it does not say a level the operator set. `trust: unknown` is no
problem: it reads as no level, with the handles it may still list.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### acquaint.contributor.set_level(store, key, level, `*`, today=None)

Write `level` for the person at `key`, for the usable handles they have now;
[`UNKNOWN`](#acquaint.contributor.UNKNOWN) removes it. The operator’s act: nothing calls this on its own.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### acquaint.contributor.uncover(entity, platform, value)

Take a handle off the list the person’s level was set for, as it is recorded (again).

It only ever lowers what a handle reads as, so whoever records a handle may do it. A
level that cannot be read is refused: mended later, it would cover the handle. Only a
person has a level: the file beside any other record is read by nobody.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.contributor.unread_identities(entity, `*`, lost_only=False, value=None, platform=None, own=False)

What of an entity’s `identities.yaml` cannot be read: handles may be missing, or read wrong.

Only what says whose handle one is counts: a note that is damaged, or there twice,
hides nobody. `lost_only` leaves out what is wrong with a platform or a status: the
value beside it is read all the same. With the `value` of a handle (and its
`platform`), a number that is read as another counts only when it can be that handle,
and what is written where nobody reads it counts when it names that handle, unless the
handle is the entity’s `own`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.contributor.unseen_identities(store, `*`, value=None, platform=None)

What is wrong with each file of handles that is not a record’s: whoever it is about is an owner nobody sees. With the `value` of a handle, a file without entries counts when it names that handle.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
