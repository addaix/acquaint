# acquaint.deslop

The deterministic half of deslop: find the patterns that make prose read as machine-written, scaled to the reader.

How strict the check is depends on the recipient’s tolerance of AI-sounding text,
recorded as `ai_tolerance` in their `style.md` (`tolerant`, `neutral`,
`averse`; anything else counts as unknown, which is neutral):

- **tolerant** enforces tier E only, with looser counts;
- **neutral** enforces E and W;
- **averse** enforces E, W and S, with the tightest counts.

Findings outside the enforced tiers are still reported, marked `enforced: False`.
The tells catalogue itself lives in `ductus` (the read-side package that gauges how
machine-written a text reads); this module reads it from there and layers the reader
calibration on top, so the two halves cannot drift apart. It is still a keyword
argument, so a list derived from the operator’s own writing replaces it without code
changes.

```pycon
>>> result = lint_text("Great question! This robust tool serves as a bridge.", tolerance="neutral")
>>> sorted({f["rule"] for f in result["findings"] if f["enforced"]})
['ai-vocabulary', 'chat-leftover', 'copula-avoidance']
>>> lint_text("Sending the export on Friday. Two sites, not five.")["ok"]
True
```

### Module Attributes

| [`LINK_REWRITING_VIAS`](#acquaint.deslop.LINK_REWRITING_VIAS)   | Where a draft goes that rewrites every link in it into an expiring redirect (the Gmail connector turns each URL into a `google.com/url` link that stops working).   |
|------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`LINK_KEEPING_VIAS`](#acquaint.deslop.LINK_KEEPING_VIAS)     | no link finding for them at all.                                                                                                                                    |

### Functions

| [`shipped_catalogue`](#acquaint.deslop.shipped_catalogue)()                              | The default catalogue: `ductus`'s tells and thresholds, this package's calibration.                               |
|---------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|
| [`lint_text`](#acquaint.deslop.lint_text)(text, \*[, tolerance, blocklist, ...]) | Check a draft against the tells catalogue at a reader's tolerance: `{"ok", "findings", "metrics", "relational"}`. |
| [`link_findings`](#acquaint.deslop.link_findings)(text, \*[, via])                   | A finding for each URL or bare domain in `text`, for a draft that goes through a link-rewriting connector.        |
| [`normalize_via`](#acquaint.deslop.normalize_via)(via)                               | `via` lower-cased with `_` and spaces as `-`; an unknown one is an error.                                         |
| [`normalize_tolerance`](#acquaint.deslop.normalize_tolerance)(value)                       | A recorded `ai_tolerance` as one of `TOLERANCES`, with a warning when it was something else.                      |
| [`recipient_card`](#acquaint.deslop.recipient_card)(entity)                           | What the check needs from a recipient's writing card (`style.md`): tolerance, disclosure, blocklist, warnings.    |
| [`text_metrics`](#acquaint.deslop.text_metrics)(text)                               | Counts the checks use: words, sentences, sentence-length variation, em-dash rate, headers, bold.                  |

### acquaint.deslop.LINK_KEEPING_VIAS *= frozenset({'direct'})*

no link finding for them at all.

* **Type:**
  Destinations that keep a link as written

### acquaint.deslop.LINK_REWRITING_VIAS *= frozenset({'gmail-connector'})*

Where a draft goes that rewrites every link in it into an expiring redirect (the Gmail
connector turns each URL into a `google.com/url` link that stops working).

### acquaint.deslop.link_findings(text, `*`, via=None)

A finding for each URL or bare domain in `text`, for a draft that goes through a
link-rewriting connector.

With `via` one of [`LINK_REWRITING_VIAS`](#acquaint.deslop.LINK_REWRITING_VIAS) the finding is enforced (tier `E`);
with one of [`LINK_KEEPING_VIAS`](#acquaint.deslop.LINK_KEEPING_VIAS) there is none; with `via` unset (the default) it
is a warning (tier `W`, not enforced) that names the rule, since a session that does
not know where the draft goes cannot tell. An unknown `via` is a `ValueError`.

```pycon
>>> [(f["tier"], f["enforced"]) for f in link_findings("see example.com/x")]
[('W', False)]
>>> [f["enforced"] for f in link_findings("https://a.dev/x", via="gmail-connector")]
[True]
>>> link_findings("https://a.dev", via="direct")
[]
>>> link_findings("Write to ada@example.com or open main.py"), link_findings("e.g. this")
([], [])
>>> [m for m in ("zoom.us/j/1", "www.example.fr", "him.Me too", "logger.info(x)")
...  if link_findings(m)]
['zoom.us/j/1', 'www.example.fr']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### acquaint.deslop.lint_text(text, `*`, tolerance='neutral', blocklist=(), catalog=None)

Check a draft against the tells catalogue at a reader’s tolerance: `{"ok", "findings", "metrics", "relational"}`.

`blocklist` holds phrases this recipient’s card says never to use; each hit is
tier E. `catalog` replaces the shipped catalogue (same schema as `tells.yaml`).
An unrecognised `tolerance` is an error here; normalise recorded values first
with [`normalize_tolerance()`](#acquaint.deslop.normalize_tolerance).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### acquaint.deslop.normalize_tolerance(value)

A recorded `ai_tolerance` as one of `TOLERANCES`, with a warning when it was something else.

```pycon
>>> normalize_tolerance("Averse"), normalize_tolerance(None)
(('averse', None), ('unknown', None))
>>> normalize_tolerance("low")[0]
'unknown'
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### acquaint.deslop.normalize_via(via)

`via` lower-cased with `_` and spaces as `-`; an unknown one is an error.

```pycon
>>> normalize_via(" Gmail_Connector "), normalize_via(None)
('gmail-connector', None)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### acquaint.deslop.recipient_card(entity)

What the check needs from a recipient’s writing card (`style.md`): tolerance, disclosure, blocklist, warnings.

`ai_tolerance` and `disclosure` come from the card’s frontmatter. Blocklist
phrases are the items of its `## Blocklist` section: the quoted phrase when an item
quotes one, else the item without its source tag.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### acquaint.deslop.shipped_catalogue()

The default catalogue: `ductus`’s tells and thresholds, this package’s calibration.

`ductus` owns the patterns and the shared rhythm thresholds – it is the read
side, and a catalogue that disagreed with the one used to *find* machine writing
would be worse than useless. What this package adds is the part `ductus`
deliberately lacks: who tolerates what.

```pycon
>>> catalogue = shipped_catalogue()
>>> sorted(catalogue)
['metrics', 'relational', 'rules', 'tolerance']
>>> len(catalogue["rules"]) > 10 and "averse" in catalogue["tolerance"]
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### acquaint.deslop.text_metrics(text)

Counts the checks use: words, sentences, sentence-length variation, em-dash rate, headers, bold.

```pycon
>>> text_metrics("One two three. Four five!")["sentences"]
2
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float)]
