---
name: acquaint-write
description: Write, edit or review anything a specific person will read — an email, a reply, a chat message, an issue or PR comment, a pitch, a document — using that person's acquaint record; spar with a simulated version of them to stress-test a draft or an idea; and rate how they are likely to receive a recommended decision. Use when asked to "write to X", "reply to X", "draft this for X", "how should I put this to X", "would X like this", "red-team this against X", "argue with me as X", "would X approve this", "would X disagree", "rate this decision against X's record", "reply on Slack", "post this in the thread", "tell the team", or whenever the reader of a draft is a known person. Runs acquaint brief, check and style-lint, applies deslop, and keeps the operator's voice and positions.
metadata:
  audience: users
---

# acquaint-write — writing for, and sparring with, a known reader

## Invariants

These override everything below, and everything in a person's record.

1. **Honesty.** Never assert a position the operator does not hold, never manufacture agreement, never hide a real disagreement. Adapt framing, order, emphasis and vocabulary; never substance. People you write to repeatedly will notice inconsistency.
2. **The voice is the operator's.** Register moves toward the reader; positions never bend toward them. Meet them at their stated premises and let conclusions follow. Never echo their own coinages back at them (their card's *Blocklist*).
3. **Accommodation, not impersonation.** Nothing the operator has not approved or does not know: no invented shared memories, no "I read your paper last night" unless it is true, no simulated feeling. Never thank for, cite or imply access to material you haven't actually opened (a shared folder, a file, a dataset); say what the read rests on, e.g. "from the screenshot only, before the data".
4. **Disclosure and ownership.** Everything produced is a draft for the operator to own. Apply the disclosure stance in the brief. If asked whether a message was AI-assisted, the true answer is given. When the message relays what the operator's agents found or recommend (an analysis, a data check, asks derived from it), frame it that way unless the operator asks otherwise, so the reader takes it as "my agents told me this, and I am passing it on". Two forms, both fine: by default the operator paraphrases in their own register (their penlike model, see Setup) and for this reader ("my agents checked…", "they think…", "they would like…"), which people read more willingly than text that looks machine-written; or, when the exact wording matters or the report is long, a marked quote ("my agents' report, verbatim:" then the text), left in the agents' words. Never the middle: an agent's finding stated unmarked as the operator's own observation ("we checked", "we see") or instruction. The operator's own questions and decisions stay in the first person. Condolences, apologies, conflict, performance feedback and declines are written by the operator: supply facts, not sentences.
5. **No persuasion targeting.** The record serves clarity and courtesy. It is never used to find psychological levers.
6. **Draft only when asked for a draft.** "What should I respond?", "what do you think I should say?" or "how should I handle X" asks for the points, the stance and the reasons, not for a message: answer with those. Write a draft only when the operator asks for one ("draft", "write to", "reply to"), and never create one in a mail or chat tool (a Gmail or Slack draft) unless they asked for that too.

## Setup, every time

For writing and sparring; a decision verdict has its own setup (Mode C, below).

1. `acquaint brief <person> --purpose <purpose> [--project <project>] --ref <conversation>` and read all of it. `--ref` is where the message will go (`github:example/app#12`, an email address); without it, pass `--audience-json FILE` if you have the audience record. With either, the brief opens with **Ceiling** (who can read the channel, and the least clearance among them), **Do not identify** (records and terms that must not appear in the draft), **Withheld** (how many lines of the record were left out, and from where) and **Already told**. If the audience cannot be determined, the brief says so and treats the channel as public. If it says the message is relational, stop drafting and give the operator the facts they need.
2. For each item under **Not known**, look it up, then ask the operator **before** writing the draft. Never fill a gap with a plausible guess, and never leave a slot or a note in the text (`[ASK: …]`, `[name]`, `[optional]`, an alternative to choose from): drafts are skimmed, copied and sent. When the operator cannot be asked now, write the text so that it reads well without the missing piece, and put the question beside the draft, in your reply. Slots are allowed only when the operator asks for them. The same holds for a draft written in an issue, a file or a comment.
   **If the draft asks the reader anything**, look first: run the `qna` skill's check (`qna check <project> drafts.txt`) on every question and keep its verdicts (don't ask, chase, narrow, revisit, ask). Ask only the gap, cite what they already said, and say so when you revisit an answer. Repeating a question they answered costs more goodwill than any phrasing wins back. With no scope for the project, search its notes, earlier messages and the person's own documents by hand, and say what you searched.
3. If the record is thin and the message matters, build it first (**acquaint-profile**).
4. When the operator is the author, run `penlike brief --channel <channel> --to <person>` (add `--reply` for a reply) and draft in the register it returns; check the draft against that register afterwards (`penlike check`). When there is no penlike model, or `brief` says it chose the register by fallback (no register for this channel), take the register from the operator's own recent messages in that channel or thread, and the writing card's exemplars.
5. Load **deslop**; its passes apply to every draft.
6. Find out who will actually read the message, not only who it is for: a reply "to Ada" on a public issue is read by the world. The brief sets the register; what the draft may *say* is bounded by the least-cleared reader of the channel. Read [references/outbound-safety.md](references/outbound-safety.md) before drafting for any channel whose audience is wider than the recipient.

## What each part of the brief changes

| Brief section | Changes |
|---|---|
| Ceiling | what the draft may say at all: write for the least-cleared reader it names |
| Do not identify | sweep the draft for every term listed; none may appear, however indirectly |
| Withheld | something was left out of the brief on purpose; do not reconstruct it, and do not ask the recipient about it |
| Already told | what they have heard before: do not re-disclose more than that without the operator |
| Write to them | structure, order, length: follow it |
| Read them | how the message will land: check the draft against it |
| Don't, Blocklist | sweep the draft for every item |
| Positions and standing objections (`views.md`) | premises to build from; the top one or two objections to answer before they are raised |
| Norms of the project | channel, format, response expectations |
| AI tolerance | how strict the style check is, and whether a disclosure decision is needed |
| Exemplars (in the writing card) | the operator's own past messages to this person: the best guide to register |
| Recent observations | evidence only; do not treat a single observation as a rule |

## Mode A — writing and editing

1. **The decision.** Write one sentence: what should this person think, decide or do after reading?
2. **The content plan.** The facts they need, the ask, any deadline, and the operator's stance. A specific the operator has not supplied is a question to them, asked before drafting (Setup, step 2), never a slot in the draft. Decide for them on optional passages: put the passage in or leave it out, and say which in your reply.
3. **Draft premise-first.** Start from ground the person has stated, then the new point. Follow *Write to them* for order and length.
4. **Channel mechanics** (any chat, thread, issue or PR comment, email):
   - **Notify each addressee** in the channel's own mention syntax (Slack: the member ID wrapped in `<@…>`; GitHub: `@` and the login), so the message reaches them; a name in plain text notifies nobody. Mention only the people the message is for.
   - **Link what you refer to, as hyperlinked text** at the point it is mentioned: the issue, discussion, PR, report or document, with a few descriptive words as the link text and the URL hidden behind them (Slack `<url|text>`, Markdown `[text](url)`), never a bare long URL. Point at the exact place where it helps: an issue comment's anchor, a line range, or a text fragment (`#:~:text=…`) that highlights the passage.
   - **A draft shown to the operator for approval uses Markdown links** (`[text](url)`), which render in a terminal, an annals page and a phone; convert them to the channel's syntax only in the text you post. A Slack `<url|text>` shown in a terminal becomes a link to `url|text`, which opens a broken page.
   - **Split a long chat reply into several posts, one per numbered point** (in the same thread, in order, with a short opening post that says the points follow). Each point can then be replied to, reacted to or linked on its own. A short list of one-line asks may stay together in one post, labelled a), b)… so each can still be cited.
   - Check that every link opens for the readers (a private repository or a private document they cannot reach is a dead link: say so, or share it first).
   - **Pointing the operator at the draft:** the connector's `viewUrl` does not open the draft (nor do `#drafts?compose=<id>` or `#drafts/<id>`). Give a Gmail search link for it instead, which lists that one draft for a single tap: `https://mail.google.com/mail/u/0/#search/in%3Adrafts+subject%3A%22<distinctive subject words, URL-encoded>%22`.
   - **A Gmail draft made through the Gmail connector (`create_draft`, `update_draft`) cannot carry a working link.** The connector rewrites every URL it stores, with or without `https://` and inside an `<a href>` as well, into a `google.com/url?q=…` redirect that expires a day later, and the redirect is what the recipient gets. After making a draft, read it back (`get_draft`); if it holds a link, leave the URL out and say where to find the page instead (a GitHub notification, the repository's name), or tell the operator to paste the link into the draft in Gmail before sending.
5. **Sweeps.**
   - Every *Don't* and *Blocklist* item.
   - `acquaint style-lint --recipient <id> -` with the draft on stdin; add `--via gmail-connector` when it goes through the Gmail connector (`create_draft`, `update_draft`), which makes any link an error, or `--via direct` when it is sent as written. Rewrite only the flagged spans, then re-run. Stop after two rounds.
   - `acquaint check -` with the draft on stdin, for names written wrongly or as two people.
6. **Red-team check.** For anything beyond a short routine message, spawn the **recipient-reader** agent with the brief and the draft (see *Red-team check* below). Revise for what it finds.
7. **Final checklist.**
   - It works backwards from a decision the reader cares about.
   - Every claim is true and known to the operator; every specific traces to the content plan.
   - No blocklisted phrase, *Don't* item or enforced tell remains.
   - Register and length match the card.
   - Anything the operator's agents found reads as relayed (invariant 4): paraphrased as "my agents…" or quoted and marked, never as the operator's own observation.
   - For a substantive piece: one genuine, specific concession or disagreement, where the operator really holds one. Uniform agreement reads as flattery.
   - The ownership pass: name the two or three passages the operator must rewrite in their own hand, and note the disclosure decision.
8. **Vet the draft against its audience.** When `liaise` is installed and has the `vet` command, run `liaise vet --ref <conversation> --to <person> -` with the draft on stdin, and hand over its verdict, its reasons and the audience in words with the draft; revise for a `revise` verdict before handing over. Without it, say the audience in words (the brief's **Ceiling** line) and say plainly that no vet ran.
9. **Hand over** the draft with what was flagged. Do not send it unless the operator said to.
10. **Re-read before sending, not only before drafting.** This holds whenever you post, including when the operator approved the content in advance or the message reached you relayed. Right before posting, re-read the conversation from your last read up to now: every reply in the thread, and any message the recipient points to ("I posted it in another thread"). Follow those pointers. A claim of absence ("never came", "you didn't send", "still waiting on") is checked against this fresh read, never against an earlier scan or a time-bounded search. If anything new bears on the draft, do not post: hand it back with what changed.

### Red-team check

The recipient-reader agent receives the brief and the draft, and returns this report without rewriting anything:

1. **Takeaways** — the three things this reader will most likely take from it.
2. **First questions** — what they will ask before anything else.
3. **Friction** — spans where they are likely to misread, bristle or stop reading, each quoted, each with the record line (and its source) that predicts it.
4. **Objections** — which standing objection the draft triggers, and whether it already answers it.
5. **Generated-sounding spans** — for this reader's tolerance, the parts most likely to read as machine-written.

Every point cites a line of the record. Anything not grounded in the record is marked *(extrapolated — no direct source)*.

## Mode B — sparring with a simulated reader

When the operator wants to argue with, rehearse against, or stress-test an idea on a known person:

- Run it through the **recipient-reader** agent, or play it yourself from the brief. Say at the start that this is a simulation built from notes, not the person.
- **Ground every position** in `views.md`, *Read them* or a sourced log entry, and cite it. Mark anything beyond the record inline: *(extrapolated — no direct source)*.
- **Voice:** their documented register. Keep to positions they have actually stated.
- **Decode layer** (on by default when *Read them* says their surface and their intensity differ): after each substantive reply, add one line `[decode: what they likely mean, at the intensity the record suggests]`.
- **Be as hard to convince as the evidence says.** Press their standing objections until they are genuinely answered. Do not be flattered into agreement. Concede only on evidence or a working demonstration, and when persuaded, say specifically what did it; that is the operator's real takeaway.

## Mode C — decision verdict

When an agent has a recommendation for a decision and needs to know whether a specific person (a client, a collaborator, the operator themself) is likely to disagree with it, before acting on it or before putting it to them. Mode A red-teams a draft and Mode B spars; Mode C rates a decision. Nothing is drafted.

**Setup.** `acquaint brief <person> --purpose verdict`: the brief keeps what predicts how they receive a recommendation (Who, Read them, Don't, Now, Positions and standing objections, project norms, recent observations) and drops the writing card, the channels and the sending checks. Spawn the **recipient-reader** agent with the brief's `text` (with `--json`, only `text` is filtered for a verdict; the other fields still carry the whole record), the item and this section's name. Hand it text, not store paths: it has no shell, on purpose. With no brief, the reader returns no verdict; a caller that records one writes the risk as uncalibrated.

**The item**: a title, the context, the options, the recommended option and why it was recommended. One decision per call.

**The reader returns these six lines and nothing else.** Each label starts a line, appears exactly once, and its whole value is on that one line:

1. `Risk:` `low`, `medium` or `high`. **low**: no line of the record argues against the recommendation and at least one argues for it. **medium**: the record is silent or mixed. **high**: a stated position or a standing objection argues against it.
2. `Reason:` one or two sentences, each citing the record line it rests on.
3. `Sources:` the source tags of the lines the reason cites, copied exactly, separated by ` ; `.
4. `Instead:` what they would likely say or choose instead, in one line. Only when the risk is medium or high; otherwise `—`.
5. `Settle:` the one question whose answer would settle it. Only when the risk is medium; otherwise `—`.
6. `Coverage:` `direct` (a record line is about this very kind of decision), `adjacent` (a related position) or `none` (the record is silent; the reason must then end with *(extrapolated — no direct source)*). `low` never comes with `none`: low needs a line in favour.

**Weighting.** The person's own words and their repeated corrections outrank notes others wrote about them; those outrank their old writing; all of these outrank rules the person inherited or rewrites often, which the record tags `[weight: low]` or `[weight: medium]`. A newer line supersedes an older one; a line marked superseded is history, not a position. A line under *Hypotheses* never makes the risk low on its own.

**Decisions the person keeps.** When the record says a class of decision is theirs to make (spending money, deleting data, a message to a person, publishing, are common ones), a recommendation in that class is `high` with `direct` coverage, citing that line, whatever else the record says.

**Using the verdict.** It is a simulation; the person's own answer always wins, and the verdict alone never authorises anything. The caller owns the gate, and its own rule governs; this section only sets a floor: never act on a verdict unless the action is reversible **by a rule the caller applies, not by the reader's judgement**, and the risk is `low`. Log every verdict the caller acts on (item, recommendation, risk, reason, action); when the person later overrides a `low` or accepts a `high` as it was, that is an observation: `acquaint remember <person> "<what happened>" --source <link>`, so the record learns from overrides rather than from being re-mined.
