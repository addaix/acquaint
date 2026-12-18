# acquaint.assets

Assets: a record’s pictures, logos, documents and templates, addressed by a stable id in a manifest, the bytes in a blob store (#41).

An entity folder may hold `assets/manifest.yaml`:

```yaml
assets:
  - id: headshot.square          # the stable key a reader asks for
    kind: photo                  # photo | logo | sound | document | template
    label: clear                 # the disclosure label, as for a fact
    alt: Ada, head and shoulders
    usage: profile pictures
    blob: 3f2a...                # sha256 of the bytes in the blob store; or ``url`` for a public one
    source: operator
    recorded: 2026-11-09
    review_by: 2027-05-09        # optional
    status: current              # current | proposed | retired
```

The git data repository never holds the bytes (binaries grow history for ever and survive
deletion in every clone). They live in a blob store keyed by sha256, any
`MutableMapping[str, bytes]`: by default a `dol` folder named by `assets_dir` (the
argument, `$ACQUAINT_ASSETS_DIR`, `assets_dir` in the config file, else
`~/.local/share/acquaint-assets`), refused when inside the data root. An S3 or in-memory
mapping swaps in without any manifest changing, because a manifest names a hash, not a place.

### Functions

| [`add_asset`](#acquaint.assets.add_asset)(store, blobs, ref, asset_id, data, ...)   | Store `data` in `blobs` under its sha256 and write (or replace) the manifest entry `asset_id`; returns the entry.                                                                                                    |
|------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`asset_problems`](#acquaint.assets.asset_problems)(text, \*, today)                     | `(severity, rule, message)` for one `assets/manifest.yaml`: shape, ids, kind, exactly one of blob/url, label, source, dates.                                                                                         |
| [`assets_dir`](#acquaint.assets.assets_dir)([path, data_root, from_config])          | The blob folder: the argument, else `$ACQUAINT_ASSETS_DIR`, else `assets_dir` in the config, else `~/.local/share/acquaint-assets`; never inside the data root (or holding it).                                      |
| [`blob_store`](#acquaint.assets.blob_store)([path, data_root])                       | The default blob store: a `dol` folder of bytes named by sha256 (made on first write).                                                                                                                               |
| [`binary_files`](#acquaint.assets.binary_files)(names[, read])                         | The entries of `names` (file names inside an entity folder) that look like binaries: by suffix, or (with `read`, a name -> text function) by a NUL or replacement character in a file that is not a known text type. |
| [`blob_lock`](#acquaint.assets.blob_lock)(folder, \*[, timeout])                    | Hold the exclusive right to add or sweep blobs in `folder` (an OS lock on `.blobs.lock` there; a process lock when there is no folder, e.g. an in-memory store).                                                     |
| [`blobs_of`](#acquaint.assets.blobs_of)(store, ref)                                | The valid blob hashes an entity's manifest names, variants included.                                                                                                                                                 |
| [`gc_assets`](#acquaint.assets.gc_assets)(store, blobs, \*[, dry_run, ...])         | `{"unreferenced", "deleted"}`: the sha256-keyed blobs no file of the data names, and those removed (none on `dry_run`).                                                                                              |
| [`get_asset`](#acquaint.assets.get_asset)(store, blobs, ref, asset_id, \*[, ...])   | `{"entry", "bytes"}` of an asset by id (`variant` picks one named in the entry's `variants`); a `url` asset has no bytes here.                                                                                       |
| [`list_assets`](#acquaint.assets.list_assets)(store, ref)                             | The manifest entries of an entity (`[]` when it has none or it does not parse; lint says why).                                                                                                                       |
| [`release_blobs`](#acquaint.assets.release_blobs)(store, blobs, hashes, \*[, ...])      | Delete from `blobs` each of `hashes` that no other entity's manifest names; returns those deleted.                                                                                                                   |

### acquaint.assets.add_asset(store, blobs, ref, asset_id, data, `*`, kind, label, source, alt='', usage='', name='', status='current', today=None)

Store `data` in `blobs` under its sha256 and write (or replace) the manifest entry `asset_id`; returns the entry.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.assets.asset_problems(text, `*`, today)

`(severity, rule, message)` for one `assets/manifest.yaml`: shape, ids, kind, exactly one of blob/url, label, source, dates.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.assets.assets_dir(path=None, `*`, data_root=None, from_config=False)

The blob folder: the argument, else `$ACQUAINT_ASSETS_DIR`, else `assets_dir` in the config, else `~/.local/share/acquaint-assets`; never inside the data root (or holding it).

The environment variable and the config must hold absolute paths (`from_config`
applies that rule to a value given directly, for tests).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### acquaint.assets.binary_files(names, read=None)

The entries of `names` (file names inside an entity folder) that look like binaries: by suffix, or (with `read`, a name -> text function) by a NUL or replacement character in a file that is not a known text type.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.assets.blob_lock(folder, `*`, timeout=30.0)

Hold the exclusive right to add or sweep blobs in `folder` (an OS lock on `.blobs.lock` there; a process lock when there is no folder, e.g. an in-memory store).

An add writes the bytes and then the manifest entry; a sweep holding this lock cannot
run in between and delete the bytes as unreferenced.

### acquaint.assets.blob_store(path=None, `*`, data_root=None)

The default blob store: a `dol` folder of bytes named by sha256 (made on first write).

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### acquaint.assets.blobs_of(store, ref)

The valid blob hashes an entity’s manifest names, variants included.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### acquaint.assets.gc_assets(store, blobs, `*`, dry_run=False, min_age=0.0, mtime=None, now=None)

`{"unreferenced", "deleted"}`: the sha256-keyed blobs no file of the data names, and those removed (none on `dry_run`).

A hash named anywhere in the data counts (so a damaged or unaddressable record keeps
its bytes); keys that are not hashes are never touched; a manifest that cannot be
read stops the sweep. `min_age` (seconds) spares blobs younger than that, judged by
`mtime(key)`: another clone may have added bytes whose manifest has not reached
this one. A mapping with no `mtime` needs `min_age=0`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.assets.get_asset(store, blobs, ref, asset_id, `*`, variant=None)

`{"entry", "bytes"}` of an asset by id (`variant` picks one named in the entry’s `variants`); a `url` asset has no bytes here.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### acquaint.assets.list_assets(store, ref)

The manifest entries of an entity (`[]` when it has none or it does not parse; lint says why).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.assets.release_blobs(store, blobs, hashes, `*`, keep_for=None)

Delete from `blobs` each of `hashes` that no other entity’s manifest names; returns those deleted.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
