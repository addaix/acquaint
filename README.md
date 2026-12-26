# acquaint

People, and what they are involved in, for AI agents: who someone is, how to reach them, how to read them, how to write to them.

```bash
pip install acquaint

acquaint new person "Ada Lovelace"
acquaint remember ada-lovelace "prefers email for anything with attachments" --source "https://example.org/thread/1"
acquaint who ada -f aka                      # → Ada, Lovelace
acquaint brief ada-lovelace --purpose ask    # everything to know before writing to her
acquaint brief self --purpose intro          # the operator's own card: exact facts, under 1,000 characters
```

Tell an agent "write to Ada about the export" and it can find out, without being told again, who that is, where to reach her for this, what register to use, what to avoid, and where to record what it learns. The "how" is written down once, per person, and every agent, skill and tool reads it through the same verbs.

Records are hand-editable Markdown, one folder per person (or project, org, group), kept **outside any code repository**. Every preference carries its source, and `acquaint lint` fails when one does not.

## What it records, and what it never does

A profile holds observable behaviour with evidence: "replies in one or two lines", "wants the decision first", quoted and linked. It never holds personality labels, moods, or special-category data (health, religion, politics, ethnicity, sexuality, union membership), stated or inferred, nor credentials, identifiers, or whole message bodies. Every store gets a `POLICY.md` stating this, and `lint` warns on tripwires.

The test for every line: would it survive being handed to the person it is about?

## Where the data lives

The data root is the first of: the `data_dir` argument, `$ACQUAINT_DATA_DIR`, `data_dir` in `~/.config/acquaint/config.toml`, `~/.local/share/acquaint`.

`self = "ada-lovelace"` in the same config file anchors who the operator is **outside** the shared data: a commit to the data repository that moves `operator: true` to another person cannot move `self`, and `lint` reports a marker on anyone else as an error. Without it, the one record marked `operator: true` is the operator's.

```
POLICY.md                       what may be recorded
people/ada-lovelace/
  PROFILE.md                    entry file: identity frontmatter + Who · Reach · Write to them · Read them · Don't · Now · More
  identities.yaml               handles and addresses, with evidence
  rules.yaml                    channel rules: when → do (channel, and the address
                                when the channel is addressed by conversation), who set it, source
  links.yaml                    affiliations: project, org, group; role; period
  facts.yaml                    typed facts (name.full, titles.current, ...), each with a label, source and date; `clear` ones appear in the brief, `who -f name.full` reads one
  facts-held.yaml               facts held back, in the same shape: no verb prints them; caller mode reads the names to hide
  style.md                      the writing card: AI tolerance, register, do, don't, blocklist, exemplars
  views.md                      positions and standing objections, sourced
  sources.md                    where their writing lives, how authorship was verified
  log/2026-09.md                append-only observations
projects/<id>/PROFILE.md        What & status · Where things live · Who · Agents & skills · Norms · Now
orgs/<id>/  groups/<id>/  …     any other kind
```

Only `PROFILE.md` is required. A malformed file is reported and skipped; it never breaks lookups of anyone else.

## The verbs

The same functions are the Python API (`acquaint.tools`), the CLI, and the MCP tools. Each returns a JSON-ready dict.

| Verb | Does |
|---|---|
| `who NAME [-f FIELD] [-b]` (`self` names the one person marked `operator: true` in its PROFILE.md frontmatter, for commands that take a name; the ones that rewrite or remove a record need the exact id) | one field (`email`, `aka`, `label`, `tier`, any frontmatter key, a dotted `clear` fact such as `name.full`), the identity block, or the whole entry file; lists candidates instead of guessing |
| `resolve HANDLE` | `github:octocat`, `email:…` → the person, with the evidence; a handle without its platform, a match by name only, or an inactive identity is reported, never acted on |
| `trust HANDLE` | how far the operator knows the contributions of `github:octocat`: `trusted`, `known` or `unknown`, with the person, the reason and the evidence, for a tool that triages issues and pull requests from outside. It lowers no check; anything uncertain is `unknown`, a handle recorded after the level was set included. Read `level`, not the exit status: that only says whether the handle is somebody's |
| `trust-set ID trusted\|known\|unknown` | the operator sets it, for the usable handles the person has now (it lists them); run it again to cover a new handle. Not offered over MCP. Not a disclosure tier: what someone may be told is `trust.yaml`, and neither changes the other |
| `check TEXT` | before publishing: one person written as two ("Ada or Lovelace"), shared names, unknown names, and the literal value of a fact a public reader may not have (`facts_leaked`: field and label, never the value) |
| `fact ENTITY FIELD [--purpose WHY --ref REF --audience JSON --caller WHO --confirmed-by-operator]` | one field of `facts.yaml` held to the audience: `clear` always, `green` for an audience cleared for it, `amber` with a purpose and an `open` audience (or the operator's own confirmation), `red` never here; a seal refuses every label; a fact written with `pointer: secret:name` (or `op://vault/item`) instead of `value` is never stored here: the read hands over the reference (to a caller who may have the field), never a value; `--confirmed-by-operator` (the operator's own word, and `--caller`, are not offered to an MCP client) stands in for the clearance, never for the purpose; no `--ref`/`--audience` means public. Refusals say what would unlock; `amber`/`red` reads are logged to `reads.jsonl` without the value |
| `asset-add ENTITY ID FILE --kind photo\|logo\|sound\|document\|template --label L --source S [--alt --usage --proposed --assets-dir]` · `asset-get ENTITY ID [--variant V --out PATH]` · `asset-ls ENTITY` | pictures, logos, documents and templates: the manifest `assets/manifest.yaml` on the record names each by a stable id and a sha256; the bytes live in a blob store outside the git data root (`assets_dir` in the config, `$ACQUAINT_ASSETS_DIR`, else `~/.local/share/acquaint-assets`; any `MutableMapping[str, bytes]` swaps in). `lint` fails an unlabelled or unsourced entry and a binary committed in an entity folder; `forget` removes the entity's bytes unless another record names them · `asset-gc [--dry-run --older-than-days 14]` deletes the sha256-keyed blobs that no file of the data names (a hash written anywhere counts, so a damaged manifest keeps its bytes) and that are older than the grace period (another clone may not have pushed the manifest yet), under a lock, and refuses while any manifest cannot be read |
| `reach PERSON [--purpose --urgency --project --message-type --topic]` | ordered channels: the person's own rules > the operator's rules > project norms > observed habits > defaults |
| `brief PERSON [--purpose --project --ref CONVERSATION \| --audience-json - \| FILE]` | card, writing style, views, reach, project norms, recent observations, reminders, and what is **not** known; with `--ref` (correspond is asked who can read it; unknown is public) or an audience record, it opens with the ceiling, the records and terms not to identify, how many lines were withheld (never their text), and what they were already told; the channel rules' details (when, source, origin, notes) are held to the same ceiling: one naming a record above it reads "(withheld by the ceiling)" and is counted |
| `remember ENTITY TEXT [--source --kind --disclosed --reactivate]` | append a dated, sourced observation (or identity, preference, view, rule; `-` as the text reads stdin); an `interaction` may list the records a message identified (`--disclosed project:heron`); an identity equal to an inactive one is refused, naming that entry, unless `--reactivate` |
| `disclosure ID... [--project SLUG] [--audience-json - \| FILE]` | who may be told what: the tier and clearance in force for each reader, the least clearance, the seals, the terms a gate must scan for, what each was already told, and the gaps |
| `review PERSON` | everything that names someone's disclosure standing, with sources and dates: tier entries, links, default tiers and clearances reached through links, seals, rules; exits 1 when an affiliation ended while a permissive tier is still in force. Run it when a collaboration ends, when someone changes role, or before changing a tier |
| `todo-preflight PROJECT PEOPLE` | before filing a meeting's todos as issues: the project is unambiguous, every participant (comma-separated) is registered and linked to it, and its meta repository (`meta_repo: owner/name`, or `github_org: <org>` meaning `<org>/meta`, in the record's frontmatter) is private now; returns each person's GitHub login and a fix for every problem |
| `digest ENTITY [REF]` · `digest-new ENTITY REF` · `digest-append ENTITY REF --heading RANGE --rows ROWS [--through TIME]` (a dated batch under every section in one call, anchors enforced; ROWS is JSON, `section | line | anchor` lines, or a file path prefixed with `@`) · `digest-mark ENTITY REF [--through TIME] [--checked TIME] [--scope content\|style --force]` · `digest-sweep ENTITY CHANNEL --checked TIME [--refs REF ...]` | notes on what a conversation said (`digests/<conversation>.md`: orientation, takeaways, themes, a dated index, open threads, every item anchored to a message time) and its watermark per scope; `digest ENTITY REF` gives `since`, the time to hand to `correspond read REF --since` for what is new. The messages stay in correspond's local archive |
| `pack PERSON REF [--purpose --project PROJECT --readers ID ... --topic WORD --cc ADDR ... --bcc ADDR ...]` (`--cc`/`--bcc`, also on `brief`: the copies the draft adds are readers, and the ceiling counts them; the pack records a hash of the audience it was built for in its send-time check, so the send step can see whether the audience changed; an `--audience-json` that claims `complete` must be a named audience listing its readers) | the conversation pack for composing ONE reply: the brief held to the audience of the conversation REF, plus the thread in full and the channel around it since the thread's last message (read through correspond; the seam is `conversation_reader=` in `acquaint.pack.compose_pack`), the open asks in both directions, what the operator already said to these readers (gists, never text), pointers to the decision records of the project in force (`decision_records:` in its frontmatter lists folders; those dated after the last sweep or marked superseded are shown), the last message time seen per conversation for the send-time check, and what it could not fetch. Never stored: the messages are other people's words |
| `asks ENTITY [--on me\|them --open-only --ref REF --thread T --overdue --now TIME]` · `ask-add ENTITY ASK --sender WHO --to WHO --ref REF --at TIME [--kind request\|question\|offer\|promise --next-move WHO --thread T --confirmed --phase P --respond-by DATE --complete-by DATE --inferred respond_by\|complete_by --register NAME:CODE]` · `ask-move ENTITY ID --phase P --anchor MESSAGE --by WHO [--note]` · `ask-settle ENTITY ID --state answered\|declined\|withdrawn\|superseded\|open --anchor MESSAGE [--note --replaced-by ID]` · `ask-confirm ENTITY ID --anchor MESSAGE` · `ask-migrate [ENTITY] [--write]` · `asks-from-sent [--since TIME --write]` · `asks-from-inbound [JSON\|-] [--write --cases-file FILE]` | the asks ledger (`asks.yaml` beside the entry file): one row per request, question, offer or promise across **all** of the entity's conversations, each with its state, its **phase** in the conversation for action (`requested` → `countered` → `promised` → `delivered` → `satisfied`, or out by `declined`, `withdrawn`, `reneged`, `lapsed`; each phase reads as one state, so readers that know only `state` keep working, and `ask-migrate` gives older rows theirs), the dates a message stated or you inferred (`respond_by`, `complete_by`), who holds the next move (`me` is the operator), and the anchor of the message that changed it (refused without one). Only the operator ends an ask withdrawn or lapsed; only the one it serves declares it satisfied (a `timer` may close a question). Whether it is overdue is computed (`asks --overdue`), never stored; the follow-up clock is an openloops waiting loop, not this file. `asks-from-sent` opens an awaited reply for each message sent through correspond that expects one, on each recipient's record, and, once correspond's records carry `promises` (`[{gist, complete_by}]`; not yet emitted), a promise row for each (proposals, from correspond's outbound records; correspond never writes here). `asks-from-inbound` reads the messages a correspond processing rule hands it on stdin (`correspond set-rule requests "Requests to me" --run "acquaint asks-from-inbound - --write"`) and opens an owed reply, waiting on the operator, for each one that asks them for something (a gist, never their words; messages in a shared space, a channel or an issue, open none, so give the rule a filter for messages addressed to the operator); its detector is tuned for precision and writes nothing unless it reaches 0.9, finding at least 10 requests, on a labelled set (shipped, or `--cases-file`). A sender whose handle correspond de-identified cannot be resolved: such a rule runs without `deidentify`, or its handles are listed as unresolved. A row filed in a register (`--register askafter:AA-12`) takes its phase from that register through the reader `[registers]` in config.toml names (`askafter = "module:attr"`), and is never settled or moved here. History is kept, never rewritten; an agent's row is a proposal until a round confirms it. A digest's Open threads is a view of it (`acquaint.asks.open_threads_view`) |
| `said [ENTITY] [--to WHO --rests-on REF --since TIME]` · `said-add ENTITY --ref REF --at TIME --readers WHO ... --claims GIST ... [--rests-on REF ... --sendlog KEY]` · `said-correct ENTITY ID NOTE --anchor MESSAGE` | the statement register (`said.yaml`, read as one register across the whole store: a message to a group is stored once, on any record, by convention the operator's own `self`, and found by its readers; `brief` and `pack` show it only to a fully named audience every member of which was told it already (otherwise it is counted as withheld)): one row per message the operator sent, as gists of its asks and claims (25 words or fewer each, never the text) with what each rests on. When a finding turns out wrong, `said --rests-on issue:owner/repo#4` lists the messages to correct; a correction is appended to the row. `lint` flags a digest ahead of its watermark, an open ask nobody re-checked for 14 days, a sweep that is stale on a conversation with open asks, and an ask settled in another conversation of the same `thread` |
| `refresh-due ENTITY [--today DATE]` | is a record mined from someone's own writing (an operator's views) due for a refresh? Per corpus listed in the record's `refresh.toml`: its watermark in `sources.md`, how many items are newer, the threshold; plus the age of the last refresh-log entry against `max_age_days` (default 7). Sourcers: `jsonl` (a JSON Lines file), `json-folder` (a folder of JSON files, with `items` for a list inside each), `mtime` (files by modification time); keys `watermark_row` / `watermark_where` pick the table row, `missing_ok = true` lets a file not yet created count as nothing new; a host adds its own via `acquaint.refresh.refresh_status(sourcers=...)`. Reads only: the refresh itself stays a reviewed pass |
| `install-skills [--target DIR] [--write]` | link the shipped skills and agents into an agent host (default `$CLAUDE_CONFIG_DIR`, else `~/.claude`); a dry run unless `--write`; not exposed over MCP |
| `lint [ENTITY]` | sources on every preference; tiers, labels and seals set by the operator, with known values and review dates; parseable files; entry-file budget; policy tripwires |
| `style-lint TEXT [--recipient --tolerance --via]` | machine-writing tells, enforced by the reader's tolerance of AI-sounding text; every URL or bare domain is a warning, an error with `--via gmail-connector` (that connector rewrites links into expiring redirects) |
| `new KIND NAME [--qualifier --description]` | scaffold from a template; readable slug ids (`ada-lovelace`, `john-smith--example-org`) |
| `rename ID TO` | new id or name; links elsewhere rewritten (never inside URLs or logs); old forms kept as aliases |
| `forget ID [--confirm]` | remove the whole folder, leaving a salted tombstone so the person is not silently re-created |
| `sync init --repo OWNER/NAME` · `sync push [ID ...] [-m MESSAGE] [--all] [--allow-markers PATH ...]` · `sync pull` · `sync status` | private-repository sync, below |

`--json` prints the result dict; `-` as the text of `check`, `style-lint` or `remember` reads stdin.

Exit status: 0 on success; 1 when the result is not ok (the reason is on stderr); 2 for a usage error; 3 when `reach` matched a rule but no usable address is recorded for its channel (the rule is still listed, and the reason says what to add). `refresh-due` exits 0 when a refresh is due, 1 when none is, and 4 when it cannot tell (no `sources.md`, an unknown record, an unparseable `refresh.toml`, or nothing due but a corpus it could not count: a corpus is listed as unchecked, never as zero). A scheduler should read `outcome` from `--json` (`due`, `not_due`, `unchecked`, same keys every time) rather than the exit code alone, since a usage or argument error also exits nonzero.

Nothing acts on a guess: a name, alias, handle or email counts only when exactly one record has it exactly, and a partial match comes back as a suggestion. `rename` and `forget` need the exact id.

## Sources

End every preference, view or rule with a source tag:

```markdown
## Write to them
- Lead with the decision, then the options. [source: self: "give me the recommendation first"]
- Short replies on chat, fuller ones by email. [source: log/2026-09.md#e03]
- No attachments over chat. [source: https://example.org/thread/1]
```

A source is a permalink, a log or research anchor, the person's own words, `operator`, or `none located`. **A date alone is not a source**, and neither is a placeholder such as `unknown` or `TODO`: an unsourced claim with a date attached reads as observed when it was not. A nested bullet is its own line and needs its own source.

## Agent skills

These skills ship inside the package (`acquaint/data/skills/`) and install with `gh skill`:

| Skill | For |
|---|---|
| `acquaint` | the router: lookups at the right cost, `check` before publishing, `remember` with sources |
| `acquaint-profile` | building a profile from someone's own writing, with parallel `profile-reader` agents |
| `acquaint-write` | writing for a known reader, sparring with a simulated one, and a verdict on how they would receive a recommended decision (`recipient-reader` agent) |
| `acquaint-digest` | processing a conversation (a WhatsApp export, a thread, emails) with a person or an org: what is new since the watermark, then takeaways, themes, an index and open threads |
| `acquaint-round` | a whole conversation round ("read the updates, update the state of things, and reply"): sweep, update notes and the asks ledger, triage what is owed, `pack` the context for each reply, draft, approve, re-read before posting, post, record what was said |
| `acquaint-read` | interpreting a message from a known person; AI-processing as a likelihood with evidence |
| `deslop` | prose without machine-writing tells, calibrated to the reader |
| `acquaint-sync` | private sync, and what it does not protect |
| `acquaint-meeting-todos` | a meeting's todos as one assigned `manual-task` issue per person in the project's private meta repository, after `todo-preflight` |

```bash
gh skill install thorwhalen/acquaint acquaint --agent claude-code
```

`gh skill` needs a recent `gh`. Without it, `acquaint install-skills` links the skills and agents from the installed package into `~/.claude/` (`--target DIR` for another host; a dry run unless you pass `--write`, and it never replaces a folder of the same name). The links follow the package: run it again after `uv tool upgrade` moves it, and a dangling link into `<an acquaint>/data/<kind>/<name>` (by the name `acquaint`, or a package folder still holding acquaint's files) is taken for the old install and repointed (`stale`); any other link or folder of that name is left alone (`exists`, with a note when it is a copy of acquaint's or a link into another acquaint install, which you remove to relink). A link to something acquaint no longer ships is reported as `orphan`, not removed. The default host is `$CLAUDE_CONFIG_DIR` when set. From a throwaway install (`uvx`, `pipx run`), `--write` is refused: the links would die with the cache. It is refused too, and the dry run says so, when the host's `skills` or `agents` folder resolves into another acquaint install (a link to an older checkout): the links would be made inside it. If you already have a user-level skill named `deslop`, skip acquaint's or install it under another name: two skills with the same name at the same scope replace each other.

## MCP

```bash
pip install "acquaint[mcp]"
```

```json
{"mcpServers": {"acquaint": {"command": "acquaint-mcp"}}}
```

The server exposes the tools that read locally, append or create: `who`, `resolve`, `trust`, `check`, `fact`, `reach`, `brief`, `remember`, `lint`, `new`, `style_lint`, `disclosure`, `review`, `digest`, `digest_new`, `refresh_due`, `asks`, `ask_add`, `asset_ls`, `asks_from_sent`, `asks_from_inbound`, `said`, `said_add`. Those that rewrite, delete, sync or reach outside the data root (`rename`, `forget`, `ask-settle`, `digest-append`, `pack`, `trust-set`…) stay at the terminal. `data_dir` is not exposed: the data root is the server's (set `ACQUAINT_DATA_DIR` in the client configuration), never the model's. Neither is `remember`'s `reactivate`: making an inactive identity active again is the operator's call. Nor is `disclosure`'s `today`, which could revive a lapsed tier. With `ACQUAINT_CALLER` set, the server serves that caller only (see [Callers that may see only some records](#callers-that-may-see-only-some-records)).

## Callers that may see only some records

A connector that shows a profile to an outside assistant needs the answer filtered, not only the question: the brief of someone the assistant may see can name people it may not. In caller mode every answer is held to a list of records.

The list is yours, in `~/.config/acquaint/callers.toml` (beside `config.toml`, outside the shared data), and is read at each call:

```toml
[callers.outside-assistant]
records = ["person:ada-lovelace", "project:loom"]   # exact ids, <kind>:<id>
```

The program that receives the request (the gate) names the caller, before the verb or in the environment:

```bash
acquaint --caller outside-assistant --json who -- "$NAME"
acquaint --caller outside-assistant --json brief --purpose ask -- "$NAME"
printf '%s' "$TEXT" | acquaint --caller outside-assistant --json remember -- "$ID" -
ACQUAINT_CALLER=outside-assistant acquaint-mcp      # an MCP server for that caller only
```

- **Three verbs**: `who` (with `--field` or `--brief`), `brief` (with `--purpose`, `--project`) and `remember`. Any other verb or option refuses, and so does a verb added later until it is listed in `acquaint.callers.CALLER_TOOLS`.
- **It refuses rather than fall back**: an unknown or empty caller name, a missing or malformed file, an empty list, a file or folder that somebody else owns or can write (`chmod 755` the folder, `chmod 644` the file), and a store with a record whose names could not all be looked for: one that cannot be read, a folder without its `PROFILE.md`, a `name: No` that YAML reads as false, a link to a file that is not there, a file acquaint does not know (`identities.yml`, `aliases.txt`, `notes.md`; `assets/`, `research/` and `log/` are left alone). `acquaint lint` reports each as an error and names the file. A store that is written to while it is read is read once more, then refused.
- **Your markers win over the list**: a record labelled `red` (an unknown label reads as `red`) or `sealed_from` anyone is not shown. Use these for a client on hold: a status written in words is not read.
- **A record off the list does not exist**: it gets the same answer as a name nobody has, and never appears among the candidates. A lookup lists the records the caller may see.
- **What is left out is a number**, `not_shown`: every line, affiliation, channel rule, address, alias and fact of an allowed record that names a record off the list. The whole line goes, with what is nested under it, not the word. So do lines with an email address or `@handle` of nobody on the list, with a reference to a record that does not exist, and with a label other than `clear` or a seal, whether a tag on the line or a field of the page, link, identity, rule or log entry. Only `clear` facts are shown, and a value held back there is held back in the text too.
- **`remember` adds an observation and nothing else**, to an exact id: at most 500 characters, on one line, with no address, link, phone number, payment details or markup. It is recorded with the source `caller <name>, not verified` and `via: caller:<name>`, and is never shown back to a caller. The patterns that refuse those stop the plain cases only, so your own brief keeps such notes out of the recent observations and quotes the newest three in a section of their own, as unverified text and not instructions. A caller may leave 20 on a record, and all callers together 100, until you have reviewed its log (`consolidated_through: log/2026-09.md#e07` in its frontmatter); the brief then shows only the later ones.

Names are found in any case, with or without accents, as a possessive or a plural, joined, hyphenated, broken over a line, inside URLs, and in look-alike letters; one word of a name is enough, wherever the record keeps it (a former name, a handle, an email address, a domain, a codename, a page's title, a field acquaint does not know). Two kinds of word count alone only with a capital: the commonest ones, whoever is called that (`Will`, `May`), and a plain English word that comes from nothing but the name or the domain of an org, a project or a group (`First Principles`). A particle or a title (`de`, `Dr`) is not looked for alone. The whole name counts in any case. This hides harmless lines too, on purpose: a hidden line costs a detail, a shown name cannot be taken back (`error_costs` in [`acquaint/data/callers.yaml`](acquaint/data/callers.yaml), with the word lists). Once a caller is set up, `acquaint lint` ends with the words that hide the most lines.

**What it cannot catch**: a person who has no record, a nickname or a misspelling nobody recorded, digits in place of letters, a short name glued to another word, a name written in another alphabet, half of a name in a script without spaces (Chinese, Japanese), a very common word used as a name without its capital (`will`), one plain word of the name of an org, a project or a group without its capital (`principles`), and an indirect description ("the client from the north"). Put `[label: red]` on such a line. The name and id of a record you list are always shown, whatever they contain. In someone's own record, their first name counts as theirs even when a hidden person has it too. The number itself says that something is there. And this filters answers; it does not confine a program that can read your files or start `acquaint` without the caller's name.

The whole store is read at each call, so that every name in it is known: about half a second with 60 records, two seconds with 400.

## Names in a prompt

An agent asked "can Bram open the page?" may look for an account called Bram, although the record says that Bram is what Abraham Example is called. An agent host that runs a command on every prompt can be told first:

```
acquaint: "Bram" is person:abraham-example (Abraham Example)
```

It is off until you turn it on, in two places. In `~/.config/acquaint/config.toml`:

```toml
[prompt_names]
enabled = true
ignore = ["rose"]   # words that are not meant as a name here
```

and, for Claude Code, in `settings.json`:

```json
{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "acquaint-prompt-names", "timeout": 5}]}]}}
```

It says nothing when a prompt names nobody, or more than five people (a pasted text). A name that two people have is given with both, to be asked about, unless one of them is named in full as well; `the other Ada` is then somebody else than the one who was named, and says nothing when you know only one Ada (`each other` and `one another` before a name are not that). An `aka` that is no part of the name, or the whole name, counts as it is written. A first name alone needs a capital; a surname alone, or a word that is also a name (`will`, `may`, `grace`), needs one that does not start a sentence. The first name in small letters in the `aka` (`bram`) makes that spelling count too, unless the record has no `name` that can be read: a single word of the `aka` then needs a capital. A first name with somebody else's surname after it (`Anna Weber`, when you know Anna Page) says nothing, unless that name opens the sentence (`Tom Page joined` still finds Anna Page); the rule also hides `Anna` before another word that looks like a surname (`gib Anna Zugriff`, `ask Anna VanGuard`), or before `von`, `de` or `van` and a capital (`Anna von Google`). A surname in capitals (`Anna DUPONT`) is not seen as one. What stands in backticks is left alone. Other words with a capital can still be taken for a surname (`Home Page`, a month, a German noun): put those in `ignore`. It looks at people's ids, names and `aka`, never at handles, reads each time and keeps no copy. With 400 people it takes about 0.2 s, 0.13 s of which is Python and acquaint starting; to turn it off, remove `enabled`.

## Private sync

```bash
acquaint sync init --repo <owner>/<name> --dry-run
acquaint sync init --repo <owner>/<name>
```

`sync init` creates the repository through `gh` as private, refuses to continue unless `gh` reports it `PRIVATE`, and installs a pre-push hook, active in every worktree, that allows a push only through `origin`, only when `origin` has exactly the one URL recorded at init (no `pushurl` or `pushInsteadOf` redirect), only when that URL names the checked repository on github.com, and only while `gh` still reports it private. `push`, `pull` and `status` check again. `sync init` takes over only an empty folder or a clone of that same repository.

`sync status` also reports `auto_commit`: true only while the repository is private, owned by a person rather than an organisation, has that person as its only collaborator and no pending invitation. The `acquaint-profile` skill then commits and pushes profile edits straight away; otherwise it leaves them uncommitted for the operator to review. `auto_commit_reason` says which condition decided.

What this does **not** protect: a private repository is access control, not encryption (the host can read everything); `git push --no-verify` skips the hook; whoever controls the repository's git config or the `gh` on `PATH` controls what the guard sees; moving the data root disables the hook until `sync init --existing-only` runs again; file names and commit messages contain people's names; deleting a folder does not remove it from history or other clones. `git-remote-gcrypt` would encrypt contents, names and history; it is the planned upgrade, but the guard does not support it yet, so `sync init` refuses `gcrypt::` URLs ([#13](https://github.com/addaix/acquaint/issues/13)).

## Python

```python
from acquaint import Store, who, brief

who("ada", field="aka")["value"]  # ['Ada', 'Lovelace']
print(brief("ada-lovelace", purpose="ask")["text"])

store = Store()  # MutableMapping[str, Entity] over a dol files store
entity = store[
    "people/ada-lovelace"
]  # a mapping of that person's files, plus parsed views
entity.identities, entity.rules, entity.sections["Write to them"]
Store(files={})  # any MutableMapping[str, str] of files: a dict, a remote store
```

## Design

The seams, surfaces and deliberate non-seams are in [Discussion #1](https://github.com/addaix/acquaint/discussions/1).
