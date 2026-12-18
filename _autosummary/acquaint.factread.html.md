# acquaint.factread

Reading one fact for an audience: the label is enforced by code here, not by asking the model to be discreet (#40).

[`read_fact()`](#acquaint.factread.read_fact) answers for one field of an entity’s `facts.yaml`, given the least
clearance among the readers of whatever is being written (computed by
`acquaint.brief.audience_clearance()`; an unknown audience is public, so `clear`):

- A **seal** (a reader the record is sealed from) refuses every label.
- `clear` otherwise always returns.
- `green` returns for a clearance of `green` or better (an audience at `involved` or above).
- `amber` returns with a `purpose` and a clearance of `amber` or better.
- `confirmed_by_operator` (the operator’s own word for this read, a CLI flag no MCP client
  can pass) stands in for the clearance of `green` and `amber`, never for the purpose.
- `red` returns only to a caller listed in `red_callers` and never when the text is
  `outgoing` (the default: fail closed).

`amber` and `red` reads, granted or refused (and probes of such a field that is not
current), add one line to the entity’s `reads.jsonl`: when, caller, field, purpose,
audience, clearance, confirmation, result. Never the value; one read is one line.

[`leaked_facts()`](#acquaint.factread.leaked_facts) is the gate’s half: which `amber` and `red` facts have their
literal value in a draft though the audience may not have them. It reads the raw file, so a
fact that is expired, proposed, unsourced or in a file with an error is still guarded.

### Functions

| [`leaked_facts`](#acquaint.factread.leaked_facts)(store, text, \*[, ...])    | `[{"entity", "field", "label"}]` for each `amber` (above `least_clearance`) or `red` fact whose value is written out in `text`, in any formatting; never the value.   |
|------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`read_fact`](#acquaint.factread.read_fact)(store, ref, field, \*[, ...]) | `{ok: True, value, label, source, recorded, stale?}` or `{ok: False, refused, unlock}` (or `missing`) for one fact of the entity at store key or ref `ref`.           |

### acquaint.factread.leaked_facts(store, text, `*`, least_clearance='clear', today=None)

`[{"entity", "field", "label"}]` for each `amber` (above `least_clearance`) or `red` fact whose value is written out in `text`, in any formatting; never the value.

Every fact in the file counts, whatever its status, dates or lint; an unknown label is
read as red; a `facts.yaml` that cannot be parsed is reported as a red finding on its
entity (the gate cannot say it is clean).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### acquaint.factread.read_fact(store, ref, field, `*`, least_clearance='clear', ceiling='world-readable', sealed=False, purpose='', caller='', confirmed_by_operator=False, red_callers=(), outgoing=True, today=None)

`{ok: True, value, label, source, recorded, stale?}` or `{ok: False, refused, unlock}` (or `missing`) for one fact of the entity at store key or ref `ref`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
