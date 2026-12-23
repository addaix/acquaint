# acquaint.redact

Finding a name in free text, however it is written: the matcher behind caller mode.

[`Names`](#acquaint.redact.Names) holds the forms that must not be seen; [`Names.found_in()`](#acquaint.redact.Names.found_in) says whether a
text has one of them. It is tuned for one error only (see `error_costs` in
`acquaint/data/callers.yaml`): a harmless text that is hidden costs little, a name that is
shown costs a lot.

A name is found whatever its case, accents, German umlaut spelling, possessive or plural,
with its words joined, hyphenated, spaced out or broken over a line, inside a longer word
(from five letters), in a URL or an HTML entity, and with letters of another alphabet that
look the same. A word that mixes alphabets counts as a name, since it cannot be compared.

It cannot find a name nobody recorded, a nickname missing from the record, a misspelling, a
short name glued to other letters (`edproject`), digits in place of letters, a name spelled
out in another alphabet, or a description that names nobody.

```pycon
>>> hidden = Names(["Zoë Quillfeather"], parts=["Zoë Quillfeather"])
>>> [hidden.found_in(t) for t in ("asked ZOE", "quill-\nfeather's plan", "zoe_quillfeather", "zoology")]
[True, True, True, False]
>>> hidden.found_in("Zoe Page agreed", allowed=Names(["Zoe Page"], exact=True))
False
```

### Functions

| [`compact`](#acquaint.redact.compact)(text)      | A name as compared when its spacing is ignored.   |
|---------------------------------------------------------------------|---------------------------------------------------|
| [`policy_words`](#acquaint.redact.policy_words)(name) | One word list of `acquaint/data/callers.yaml`.    |
| [`words`](#acquaint.redact.words)(text)        | The words of a text as they are compared.         |

### Classes

| [`Names`](#acquaint.redact.Names)([whole, parts, given, titles, loose, ...])   | A set of names to look for in text.   |
|-----------------------------------------------------------------------------------------------------|---------------------------------------|

### *class* acquaint.redact.Names(whole=(), parts=(), `*`, given=(), titles=(), loose=(), handles=(), title_handles=(), but=frozenset({}), exact=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A set of names to look for in text.

`whole` are forms that name somebody as they stand (a full name, an alias, a handle, an
email). `parts` are names whose every word counts by itself too (`Zoë`, `Page`), less
the words that name nobody (`not_alone`); a name made only of those (`Al Do`), and the
first word of a `given` name (`Van Bracken`), count with a capital. `titles` are the
names of orgs and projects: as `parts`, but a plain English word of one
(`title_common`: `First Principles`) counts with a capital only, unless something
else asks for it in any case. `loose` are forms that hold a name among other things (a
project’s codename): each word counts, less the forms in `but`; and a loose form of one
word may be several glued together (`zoequillfeather`), so its beginnings and ends count
as words. `handles` are loose too, and their `handle_words` (`dev`) count for nothing;
in `title_handles` (the domain of an org or a project), plain words follow the rule of
titles, the glued ones too (`firstprinciples`). `exact` keeps to the forms as written, with no search inside longer words:
right for what may be *shown*.

```pycon
>>> handles = Names(handles=["zoe.quillfeather_dev", "zoebracken"])
>>> [handles.found_in(t) for t in ("Quillfeather", "for Bracken", "the dev team")]
[True, True, False]
>>> title = Names(["Open Quill"], titles=["Open Quill"])
>>> [title.found_in(t) for t in ("the quill plan", "ask Open", "an open door", "open quill")]
[True, True, False, True]
```

#### *property* forms *: [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

The forms looked for, compacted.

#### found_in(text, `*`, allowed=None)

Whether `text` has one of these names, other than wholly inside a name that is `allowed`.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### *property* words_in_any_case *: [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

The single words looked for whatever their case.

### acquaint.redact.compact(text)

A name as compared when its spacing is ignored.

```pycon
>>> compact("Zoë Quill-Feather")
'zoequillfeather'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### acquaint.redact.policy_words(name)

One word list of `acquaint/data/callers.yaml`.

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.redact.words(text)

The words of a text as they are compared.

```pycon
>>> words("Zoë's O’Brien-Łuk")
['zoe', 'o', 'brien', 'luk']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
