# acquaint.prompt_names

Names in a prompt, resolved before an agent answers it: the `acquaint-prompt-names` hook.

A question such as “can Bram open the page?” does not read as being about people, so an
agent may look for an account called Bram and find none, when the record has said all
along that Bram is what someone else is called. This command, run by an agent host each
time a prompt is sent (Claude Code’s `UserPromptSubmit`), prints one line per person the
prompt names:

```default
acquaint: "Bram" is person:abraham-example (Abraham Example)
```

and nothing at all when it names nobody. It is off until `config.toml` says so:

```default
[prompt_names]
enabled = true
ignore = ["rose"]     # words that are not meant as a name here
```

It reads each person’s names in one pass and keeps no copy of them, so a record that is
forgotten is forgotten here too. It never fails a prompt: a store or a record that cannot
be read is left out, silently, since what a hook prints is read as context.

```pycon
>>> from acquaint.store import Store
>>> store = Store(files={"people/abraham-example/PROFILE.md":
...     "---\nname: Abraham Example\naka: [Bram]\n---\n"})
>>> lines_for("Can Bram open the page?", names_in(store.files))
['acquaint: "Bram" is person:abraham-example (Abraham Example)']
>>> lines_for("Can we open the page?", names_in(store.files))
[]
```

### Functions

| [`entry_files`](#acquaint.prompt_names.entry_files)(root)                       | The people's entry files under a data root, by their path in the store.                                                                                             |
|------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`lines_for`](#acquaint.prompt_names.lines_for)(prompt, people, \*[, ignore]) | One line for each name of the prompt that is somebody's, in the order they come.                                                                                    |
| [`main`](#acquaint.prompt_names.main)()                                  | The hook: reads the host's JSON (`{"prompt": …}`) on stdin, prints what [`lines_for()`](#acquaint.prompt_names.lines_for) finds, and always ends with 0. |
| [`names_in`](#acquaint.prompt_names.names_in)(files)                         | Every person's names, from the store's `files`: the id, the name and its parts, and the `aka` of the entry file.                                                    |
| [`settings`](#acquaint.prompt_names.settings)([text])                        | `[prompt_names]` of `config.toml`: `{enabled, ignore}`, off unless it says `enabled = true` and nothing about it is wrong.                                          |

### Classes

| [`Named`](#acquaint.prompt_names.Named)(slug, name, forms[, first, parts])   | A person's id, the name they go by, and what they are called: `forms`, which count as they are written, `first`, the first word of the name, which needs a capital when it stands alone, and `parts`, its later words, whose capital must not be the one that starts a sentence.   |
|---------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### *class* acquaint.prompt_names.Named(slug, name, forms, first=(), parts=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A person’s id, the name they go by, and what they are called: `forms`, which
count as they are written, `first`, the first word of the name, which needs a capital
when it stands alone, and `parts`, its later words, whose capital must not be the one
that starts a sentence.

### acquaint.prompt_names.entry_files(root)

The people’s entry files under a data root, by their path in the store. Read
directly: opening the store takes longer than all of this, and a prompt waits.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.prompt_names.lines_for(prompt, people, `*`, ignore=())

One line for each name of the prompt that is somebody’s, in the order they come.

The longest run of words wins (“Ada Lovelace” is one name, not two), and a name that
several people have is given with all of them, to be asked about, never picked.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.prompt_names.main()

The hook: reads the host’s JSON (`{"prompt": …}`) on stdin, prints what
[`lines_for()`](#acquaint.prompt_names.lines_for) finds, and always ends with 0.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.prompt_names.names_in(files)

Every person’s names, from the store’s `files`: the id, the name and its parts,
and the `aka` of the entry file. Handles are left out: they are not what a prompt
calls somebody, and many are ordinary words.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`Named`](#acquaint.prompt_names.Named)]

### acquaint.prompt_names.settings(text=None)

`[prompt_names]` of `config.toml`: `{enabled, ignore}`, off unless it says
`enabled = true` and nothing about it is wrong.

```pycon
>>> settings('[prompt_names]\nenabled = true\nignore = ["rose"]')
{'enabled': True, 'ignore': ['rose']}
>>> settings("")["enabled"], settings("[prompt_names]\nenabled = 1")["enabled"]
(False, False)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
