"""The asks ledger and the statement register: rows, anchors, proposals, and the staleness lint."""

import functools
import os
from datetime import timezone

import pytest

from acquaint import tools
from acquaint.asks import (
    ask_problems,
    list_asks,
    list_said,
    new_ask,
    new_said,
    open_threads_view,
    read_asks,
    read_said,
    settle_ask,
)
from acquaint.digests import mark_digest, new_digest
from acquaint.lint import lint_store
from acquaint.store import AcquaintError

REF = "slack:example-org/C0EXAMPLE"
T0 = "2026-11-03T10:15:00+01:00"



def test_an_ask_names_who_holds_the_next_move():
    ask = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send the numbers")
    assert (ask["id"], ask["state"], ask["next"]) == ("a1", "open", "ada-lovelace")
    promise = new_ask([ask], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="I will review it", kind="promise")
    assert (promise["id"], promise["next"]) == ("a2", "me")


def test_an_ask_is_a_gist_with_a_real_time():
    with pytest.raises(AcquaintError, match="25 or fewer"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="word " * 26)
    with pytest.raises(AcquaintError, match="ISO 8601"):
        new_ask([], sender="me", to="x", ref=REF, at="yesterday", ask="a")
    with pytest.raises(AcquaintError, match="kind"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a", kind="demand")


def test_settling_needs_an_anchor_and_keeps_the_history(tmp_path):
    data = tmp_path / "data"
    tools.new("person", "Ada Lovelace", data_dir=str(data))
    out = tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, confirmed=True, data_dir=str(data))
    with pytest.raises(AcquaintError, match="anchor"):
        tools.ask_settle("ada-lovelace", "a1", state="answered", anchor="  ", data_dir=str(data))
    with pytest.raises(AcquaintError, match="state must be"):
        tools.ask_settle("ada-lovelace", "a1", state="done", anchor=T0, data_dir=str(data))
    with pytest.raises(AcquaintError, match="no row"):
        tools.ask_settle("ada-lovelace", "a9", state="answered", anchor=T0, data_dir=str(data))
    settled = tools.ask_settle(
        "ada-lovelace", "a1", state="answered", anchor="2026-11-05T09:00:00+01:00", data_dir=str(data)
    )["ask"]
    assert settled["state"] == "answered" and settled["next"] == "nobody"
    assert [h["state"] for h in settled["history"]] == ["open", "answered"]
    assert settled["ask"] == out["ask"]["ask"] and settled["at"] == T0  # the ask itself never changes
    assert tools.asks("ada-lovelace", open_only=True, data_dir=str(data))["asks"] == []


def test_an_agents_row_is_a_proposal_until_confirmed(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Review the draft", sender="ada-lovelace", to="me", ref=REF, at=T0, data_dir=data)  # an agent's row: a proposal by default
    with pytest.raises(AcquaintError, match="proposal"):
        tools.ask_settle("ada-lovelace", "a1", state="answered", anchor=T0, data_dir=data)
    assert "(proposed)" in tools.asks("ada-lovelace", data_dir=data)["text"]
    confirmed = tools.ask_confirm("ada-lovelace", "a1", anchor=T0, data_dir=data)["ask"]
    assert "proposed" not in confirmed
    tools.ask_settle("ada-lovelace", "a1", state="declined", anchor="2026-11-04T08:00:00+01:00", data_dir=data)


def test_listing_by_who_holds_the_move(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, data_dir=data)
    tools.ask_add("ada-lovelace", "Review the plan", sender="ada-lovelace", to="me", ref="slack:other", at="2026-11-02T10:00:00+01:00", data_dir=data)
    on_me = tools.asks("ada-lovelace", on="me", data_dir=data)["asks"]
    on_them = tools.asks("ada-lovelace", on="them", data_dir=data)["asks"]
    assert [r["ask"] for r in on_me] == ["Review the plan"]
    assert [r["ask"] for r in on_them] == ["Send the numbers"]
    assert [r["id"] for r in tools.asks("ada-lovelace", data_dir=data)["asks"]] == ["a2", "a1"]  # oldest ask first
    with pytest.raises(AcquaintError, match="'me' or 'them'"):
        tools.asks("ada-lovelace", on="you", data_dir=data)


def test_the_open_threads_view_is_the_ledger_for_one_conversation():
    rows = [
        new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send the numbers"),
        {**new_ask([], sender="me", to="x", ref="slack:other", at=T0, ask="Elsewhere"), "id": "a2"},
    ]
    assert open_threads_view(rows, REF) == [f"- Send the numbers: waiting on ada-lovelace [at: {T0}] (a1)"]


def test_the_statement_register_holds_gists_and_finds_what_rests_on_a_finding(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    with pytest.raises(AcquaintError, match="25 or fewer"):
        tools.said_add("ada-lovelace", ref=REF, at=T0, readers=["ada-lovelace"], claims=["word " * 40], data_dir=data)
    tools.said_add(
        "ada-lovelace", ref=REF, at=T0, readers=["ada-lovelace", "alan-turing"],
        claims=["The build is 20% faster"], rests_on=["measurement:bench-3", "issue:example-org/demo#4"], data_dir=data,
    )
    tools.said_add("ada-lovelace", ref="slack:other", at="2026-11-04T10:00:00+01:00", readers=["alan-turing"],
                   claims=["We ship Friday"], rests_on=["decision:adr-7"], data_dir=data)
    hits = tools.said("ada-lovelace", rests_on="issue:example-org/demo", data_dir=data)["said"]
    assert [r["id"] for r in hits] == ["s1"]
    assert [r["id"] for r in tools.said("ada-lovelace", to="alan-turing", data_dir=data)["said"]] == ["s1", "s2"]
    assert [r["id"] for r in tools.said("ada-lovelace", since="2026-11-04T00:00:00+01:00", data_dir=data)["said"]] == ["s2"]
    fixed = tools.said_correct("ada-lovelace", "s1", "Measured on the wrong machine", anchor="2026-11-09T10:00:00+01:00", data_dir=data)["said"]
    assert fixed["claims"] == ["The build is 20% faster"] and len(fixed["corrections"]) == 1  # not rewritten
    with pytest.raises(AcquaintError, match="no statement"):
        tools.said_correct("ada-lovelace", "s9", "x", anchor=T0, data_dir=data)


def test_lint_flags_a_digest_ahead_of_its_watermark_and_stale_open_rows(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    new_digest(ada, REF, today="2026-11-04")
    mark_digest(ada, REF, "2026-11-01T00:00:00+01:00", checked="2026-11-01T00:00:00+01:00", today="2026-11-04")
    text = ada["digests/slack-example-org-c0example.md"]
    ada["digests/slack-example-org-c0example.md"] = text.replace(
        "## Takeaways\n", f"## Takeaways\n- A later decision. [at: {T0}]\n", 1
    )
    ada["asks.yaml"] = (
        "asks:\n- {id: a1, kind: request, from: me, to: ada-lovelace, ref: 'slack:example-org/C0EXAMPLE', "
        f"at: '{T0}', ask: Send it, state: open, next: ada-lovelace, "
        f"history: [{{state: open, anchor: '{T0}', recorded: '2026-11-03'}}]}}\n"
    )
    found = {rule for _, _, rule, _ in ask_problems(ada, today="2026-12-01")}
    assert {"digest-ahead-of-watermark", "ask-unchecked", "sweep-stale"} <= found
    quiet = {rule for _, _, rule, _ in ask_problems(ada, today="2026-11-05")}
    assert "ask-unchecked" not in quiet and "sweep-stale" not in quiet
    assert any(f["rule"] == "ask-unchecked" for f in lint_store(store, "people/ada-lovelace", today="2026-12-01")["warnings"])


def test_lint_flags_an_ask_settled_in_another_conversation(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    ada["asks.yaml"] = (
        "asks:\n"
        f"- {{id: a1, kind: request, from: me, to: ada-lovelace, ref: 'slack:one', at: '{T0}', ask: Send it, state: open, next: ada-lovelace, thread: q4, history: [{{state: open, anchor: '{T0}', recorded: '2026-11-03'}}]}}\n"
        f"- {{id: a2, kind: request, from: me, to: ada-lovelace, ref: 'slack:two', at: '{T0}', ask: Send it, state: answered, next: nobody, thread: q4, history: [{{state: answered, anchor: '{T0}', recorded: '2026-11-03'}}]}}\n"
    )
    found = ask_problems(ada, today="2026-11-04")
    assert [rule for _, _, rule, _ in found] == ["settled-elsewhere"]


def test_lint_errors_for_a_broken_ledger(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    good = f"at: '{T0}', ask: a, next: nobody"
    ada["asks.yaml"] = (
        f"asks:\n- {{id: a1, kind: request, from: me, to: x, ref: r, state: answered, {good}}}\n"
        f"- {{id: a1, kind: request, from: me, to: x, ref: r, state: open, {good}}}\n- {{id: a3}}\n"
    )
    rules = [rule for severity, _, rule, _ in ask_problems(ada, today="2026-11-04") if severity == "error"]
    assert rules == ["closed-without-anchor", "duplicate-id", "malformed-row"]
    ada["asks.yaml"] = "asks: [1"
    assert [r for _, _, r, _ in ask_problems(ada)] == ["unparseable"]
    with pytest.raises(AcquaintError):
        read_asks(ada)


def test_a_fresh_digest_is_clean_even_with_an_old_watermark(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    new_digest(ada, REF, today="2026-11-04")  # its template shows an example anchor in a comment
    assert ask_problems(ada, today="2026-11-05") == []
    mark_digest(ada, REF, "2026-01-01T00:00:00+01:00")
    assert ask_problems(ada, today="2026-11-05") == []


def test_hand_edited_rows_never_break_lint_or_the_listings(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    ada["asks.yaml"] = (
        "asks:\n- {id: a1, history: oops, kind: request, from: me, to: x, ref: [r], at: t, ask: a, state: open, next: x}\n"
        "- {id: 2, kind: request, from: me, to: x, ref: r}\n"
        f"- {{id: a3, kind: request, from: me, to: x, ref: r, at: '{T0}', ask: ok, state: open, next: x}}\n"
    )
    ada["said.yaml"] = "said:\n- {id: s1, ref: r, at: t, readers: ada-lovelace, claims: [x]}\n- {id: s2}\n"
    rules = [rule for _, _, rule, _ in ask_problems(ada, today="2026-11-04")]
    assert rules.count("malformed-row") == 4
    assert [r["id"] for r in list_asks(read_asks(ada))] == ["a3"]
    assert list_said(read_said(ada)) == []
    assert lint_store(store, "people/ada-lovelace")["checked"] == 1  # no "unreadable" error replaces the findings
    assert not any(f["rule"] == "unreadable" for f in lint_store(store, "people/ada-lovelace")["errors"])


def test_the_gist_limits_keep_message_bodies_out():
    with pytest.raises(AcquaintError, match="characters"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="word_" * 300)
    with pytest.raises(AcquaintError, match="at most per message"):
        new_said([], ref=REF, at=T0, readers=["x"], claims=["a claim"] * 11)
    with pytest.raises(AcquaintError, match="characters"):
        new_said([], ref="r" * 300, at=T0, readers=["x"], claims=["a"])
    with pytest.raises(AcquaintError, match="offset"):
        new_ask([], sender="me", to="x", ref=REF, at="2026-11-03T10:15:00", ask="a")


def test_reopening_restores_the_holder_and_superseding_names_its_replacement():
    one = new_ask([], sender="me", to="ada", ref=REF, at=T0, ask="Send it")
    two = {**new_ask([one], sender="me", to="ada", ref=REF, at=T0, ask="Send it again"), "id": "a2"}
    settle_ask(one, state="answered", anchor=T0)
    assert one["next"] == "nobody"
    settle_ask(one, state="open", anchor=T0)
    assert one["next"] == "ada"  # reopened: back with the one asked, not with nobody
    with pytest.raises(AcquaintError, match="replaced_by"):
        settle_ask(one, state="superseded", anchor=T0, rows=[one, two])
    with pytest.raises(AcquaintError, match="no row"):
        settle_ask(one, state="superseded", anchor=T0, rows=[one, two], replaced_by="a9")
    with pytest.raises(AcquaintError, match="superseded only"):
        settle_ask(one, state="answered", anchor=T0, replaced_by="a2")
    settle_ask(one, state="superseded", anchor=T0, rows=[one, two], replaced_by="a2")
    assert one["history"][-1]["replaced_by"] == "a2"
    offer = new_ask([], sender="me", to="ada", ref=REF, at=T0, ask="I could send it", kind="offer")
    assert offer["next"] == "ada"  # an offer waits on its recipient


def test_asks_sort_by_time_not_by_text_and_the_operator_is_case_blind():
    later = new_ask([], sender="Me", to="ada", ref=REF, at="2026-11-03T10:00:00+05:00", ask="Earlier in UTC", kind="promise")
    earlier = {**new_ask([later], sender="me", to="ada", ref=REF, at="2026-11-03T06:00:00+00:00", ask="Later in UTC"), "id": "a2"}
    assert later["next"] == "me"
    assert [r["ask"] for r in list_asks([earlier, later])] == ["Earlier in UTC", "Later in UTC"]


def test_a_superseded_sibling_does_not_flag_the_open_row(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    ada["asks.yaml"] = (
        "asks:\n"
        f"- {{id: a1, kind: request, from: me, to: x, ref: 'slack:one', at: '{T0}', ask: Send it, state: open, next: x, thread: q4, history: [{{state: open, anchor: '{T0}', recorded: '2026-11-03'}}]}}\n"
        f"- {{id: a2, kind: request, from: me, to: x, ref: 'slack:two', at: '{T0}', ask: Send it, state: superseded, next: nobody, thread: q4, history: [{{state: superseded, anchor: '{T0}', recorded: '2026-11-03', replaced_by: a1}}]}}\n"
    )
    assert ask_problems(ada, today="2026-11-04") == []


def test_asks_with_a_ref_return_the_open_threads_view(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, data_dir=data)
    out = tools.asks("ada-lovelace", ref=REF, data_dir=data)
    assert out["open_threads"] == [f"- Send the numbers: waiting on ada-lovelace [at: {T0}] (a1)"]
    assert tools.asks("ada-lovelace", data_dir=data)["open_threads"] is None


def test_the_register_is_one_query_across_the_store(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.new("person", "Alan Turing", data_dir=data)
    tools.new("person", "Grace Hopper", data_dir=data)
    # one message to a group, stored once, on a third record
    tools.said_add("grace-hopper", ref=REF, at=T0, readers=["ada-lovelace", "alan-turing"], claims=["The build is 20% faster"], rests_on=["measurement:bench-3"], data_dir=data)
    tools.said_add("ada-lovelace", ref="slack:other", at="2026-11-04T10:00:00+01:00", readers=["ada-lovelace"], claims=["We ship Friday"], data_dir=data)
    assert [r["stored_on"] for r in tools.said(rests_on="measurement:bench-3", data_dir=data)["said"]] == ["people/grace-hopper"]
    assert [r["id"] for r in tools.said("alan-turing", data_dir=data)["said"]] == ["s1"]  # found by its readers, not where it is stored
    assert len(tools.said(data_dir=data)["said"]) == 2
    assert len(tools.said("grace-hopper", data_dir=data)["said"]) == 1


def test_the_brief_already_told_reads_the_register_within_the_ceiling(store, put):
    from test_brief_ceiling import PUBLIC as PUBLIC_AUDIENCE, _fixture
    from test_disclosure_schema import ADA, TODAY
    from acquaint.asks import new_said, write_said
    from acquaint.brief import compose_brief

    here = "github:example/app#12"
    _fixture(store, put)
    write_said(store[ADA], [
        new_said([], ref=here, at=T0, readers=["ada"], claims=["Heron ships in March"], recorded="2026-11-01"),
        {**new_said([], ref=here, at="2026-11-04T10:00:00+01:00", readers=["ada"], claims=["We ship Friday"], rests_on=["decision:adr-7"], recorded="2026-11-04"), "id": "s2"},
        # said elsewhere, privately: a public audience is not handed it
        {**new_said([], ref="whatsapp:ada", at="2026-11-05T10:00:00+01:00", readers=["ada"], claims=["Privately: I may leave the team"], recorded="2026-11-05"), "id": "s3"},
        # the conversation's own name is above the ceiling
        {**new_said([], ref="github:example/heron-private#3", at="2026-11-06T10:00:00+01:00", readers=["ada"], claims=["Fine"], recorded="2026-11-06"), "id": "s4"},
    ])
    brief = compose_brief(store, ADA, ref=here, audience_reader=lambda ref: PUBLIC_AUDIENCE, today=TODAY)
    # a public (or unknown) audience is handed nothing from the register, said here or elsewhere; the count says so
    assert brief["already_said"] == [] and {"entity": "statements", "count": 4} in brief["withheld"]
    assert "We ship Friday" not in brief["text"] and "leave the team" not in brief["text"] and "earlier statement(s)" in brief["text"]
    assert "already_said" not in compose_brief(store, ADA, today=TODAY)


def test_a_complete_audience_gets_what_its_own_readers_were_told_elsewhere(store, put):
    from test_brief_ceiling import ONLY_ADA, _fixture
    from test_disclosure_schema import ADA, TODAY
    from acquaint.asks import new_said, write_said
    from acquaint.brief import compose_brief

    _fixture(store, put)
    write_said(store[ADA], [
        new_said([], ref="slack:elsewhere", at=T0, readers=["ada@example.org"], claims=["We ship Friday"], recorded="2026-11-01"),  # a handle: resolved to her record
        {**new_said([], ref="slack:group", at=T0, readers=["ada", "bram"], claims=["Group news"], recorded="2026-11-01"), "id": "s2"},  # told to bram as well: shown to Ada's audience (for ONLY_ADA nothing is above the ceiling), without naming him
        {**new_said([], ref="github:example/heron-private#3", at=T0, readers=["ada"], claims=["Fine"], recorded="2026-11-01"), "id": "s3"},  # the conversation's own name
        {**new_said([], ref="slack:x", at=T0, readers=["ada"], claims=["Revenue is 2M [ Label: red ]"], recorded="2026-11-01"), "id": "s4"},  # a label tag, any case
        {**new_said([], ref="slack:y", at=T0, readers=["dee@example.org"], claims=["Said to someone else"], recorded="2026-11-01"), "id": "s5"},  # Ada is not a reader
    ])
    brief = compose_brief(store, ADA, ref=ONLY_ADA["ref"], audience=None, audience_reader=lambda ref: ONLY_ADA, today=TODAY)
    # Ada alone reads this: everything said to her is hers to be told again, but the tagged row and the one not to her stay out
    assert [r["id"] for r in brief["already_said"]] == ["s1", "s2", "s3"]
    assert {"entity": "statements", "count": 2} in brief["withheld"]  # s4 (a label tag, any case) and s5 (stored here, but said to someone else)


def test_a_row_is_shown_only_when_everyone_in_the_audience_was_told_it():
    from acquaint.asks import project_ask, project_statement, within_audience

    context = {"ref": "slack:t", "reader_keys": ["people/ada", "people/bram"], "complete": True, "terms": ["Heron"]}
    base = {"id": "s", "at": T0, "ref": "slack:t", "claims": ["ok"], "rests_on": [], "extra": "never shown", "stored_on": "people/x"}
    rows = [
        {**base, "id": "one", "readers": ["ada"], "reader_keys": ["people/ada"]},  # told to Ada only: Bram would learn it
        {**base, "id": "both", "readers": ["ada", "bram"], "reader_keys": ["people/ada", "people/bram"]},
        {**base, "id": "more", "readers": ["ada", "bram", "dee"], "reader_keys": ["people/ada", "people/bram", "people/dee"]},
        {**base, "id": "none", "readers": [], "reader_keys": []},
        {**base, "id": "tagged", "readers": ["ada", "bram"], "reader_keys": ["people/ada", "people/bram"], "claims": ["a [LABEL : red]"]},
        {**base, "id": "named", "readers": ["ada", "bram"], "reader_keys": ["people/ada", "people/bram"], "corrections": [{"recorded": "2026-11-09", "note": "the Herons slipped"}]},
    ]
    shown, left_out = within_audience(None, rows, context, readers_of=lambda r: r["readers"], project=project_statement)
    assert [r["id"] for r in shown] == ["both", "more"] and left_out == 4
    assert all("extra" not in r for r in shown)  # an explicit allowlist: what is checked is what is shown
    assert within_audience(None, rows, {**context, "complete": False}, readers_of=lambda r: r["readers"], project=project_statement)[0] == []
    ask = {"id": "a1", "kind": "promise", "from": "me", "to": "me", "ref": "slack:t", "at": T0, "ask": "Tell Ada", "state": "open", "next": "me", "note": "x"}
    assert within_audience(None, [ask], context, readers_of=lambda r: [p for p in (r["from"], r["to"]) if p != "me"], project=project_ask)[1] == 1


def test_one_unreadable_register_file_is_said_not_silent(tmp_path):
    data = tmp_path / "data"
    tools.new("person", "Ada Lovelace", data_dir=str(data))
    tools.new("person", "Grace Hopper", data_dir=str(data))
    (data / "people" / "grace-hopper" / "said.yaml").write_text("said:\n- {id: s1, ref: slack:g\n", encoding="utf-8")
    out = tools.said(data_dir=str(data))
    assert out["unreadable"] == ["people/grace-hopper"] and "could not be read" in out["summary"]


def test_said_correct_names_the_record_that_holds_the_statement(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.new("person", "Grace Hopper", data_dir=data)
    for who in ("ada-lovelace", "grace-hopper"):
        tools.said_add(who, ref=REF, at=T0, readers=["ada-lovelace"], claims=["A claim"], data_dir=data)
    tools.said_correct("ada-lovelace", "people/grace-hopper#s1", "Wrong", anchor=T0, data_dir=data)
    rows = {r["stored_on"]: r for r in tools.said(data_dir=data)["said"]}
    assert rows["people/grace-hopper"].get("corrections") and not rows["people/ada-lovelace"].get("corrections")


def test_mentions_match_whole_words_not_fragments():
    from acquaint.asks import mentions

    assert not mentions(["H."], "Launch moved to March.") and not mentions(["al"], "We shall go")  # short terms: whole words
    assert mentions(["Heron"], "ask HERON about it") and mentions(["José"], "Jose said")
    assert mentions(["Heron"], "#HeronLaunch, Herons, HeronCorp") and mentions(["苍鹭"], "关于苍鹭项目")  # long and spaceless terms: anywhere
    assert mentions(["Heron"], "Her​on is late")  # zero-width characters do not hide a name


def test_open_threads_in_the_digest_and_the_ledger_are_flagged_and_the_view_is_served(store, put, tmp_path):
    from acquaint.digests import append_batch

    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    new_digest(ada, REF, today="2026-11-04")
    append_batch(ada, REF, heading="Nov", rows={"Open threads": [f"Send the numbers [at: {T0}]"]}, through=T0)
    assert not any(rule == "open-threads-in-two-places" for _, _, rule, _ in ask_problems(ada, today="2026-11-05"))
    ada["asks.yaml"] = (
        "asks:\n"
        f"- {{id: a1, kind: request, from: me, to: ada-lovelace, ref: '{REF}', at: '{T0}', ask: Send the numbers, state: open, next: ada-lovelace, history: [{{state: open, anchor: '{T0}', recorded: '2026-11-03'}}]}}\n"
    )
    assert any(rule == "open-threads-in-two-places" for _, _, rule, _ in ask_problems(ada, today="2026-11-05"))


def test_the_digest_tool_serves_the_open_threads_view(tmp_path):
    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.digest_new("ada-lovelace", REF, data_dir=data)
    tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, data_dir=data)
    assert tools.digest("ada-lovelace", REF, data_dir=data)["open_threads"] == [f"- Send the numbers: waiting on ada-lovelace [at: {T0}] (a1)"]


#: How long the contention test lets a writer wait for the lock (seconds).
_TEST_LOCK_TIMEOUT = 120.0


def test_many_writers_at_once_lose_no_row_and_reuse_no_id(tmp_path, monkeypatch):
    """The read-modify-write of asks.yaml / said.yaml is locked, ids are picked under the lock (#82).

    The whole run takes about as long as the product's lock wait (each locked write costs tens
    of milliseconds on a slow disk and the lock is not fair), so a starved thread could time out on a
    loaded machine (#101). The test waits longer; the product default stays as it is.
    """
    import threading

    from acquaint import asks

    real_lock = asks.ledger_lock
    monkeypatch.setattr(
        asks, "ledger_lock", lambda entity, file: real_lock(entity, file, timeout=_TEST_LOCK_TIMEOUT)
    )

    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    n_threads, per_thread = 8, 12
    errors = []

    def worker(i):
        try:
            for j in range(per_thread):
                tools.ask_add("ada-lovelace", f"Ask {i}-{j}", sender="me", to="ada-lovelace", ref=REF, at=T0, data_dir=data)
                tools.said_add("ada-lovelace", ref=REF, at=T0, readers=["ada-lovelace"], claims=[f"Claim {i}-{j}"], data_dir=data)
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    rows = tools.asks("ada-lovelace", data_dir=data)["asks"]
    said = tools.said("ada-lovelace", data_dir=data)["said"]
    total = n_threads * per_thread
    assert len(rows) == total and len({r["id"] for r in rows}) == total  # no lost row, no duplicate id
    assert len(said) == total and len({r["id"] for r in said}) == total
    assert not [p for p in (tmp_path / "data" / "people" / "ada-lovelace").iterdir() if p.name.endswith(".tmp")]  # no temporary file left


def test_writers_in_separate_processes_do_not_collide_either(tmp_path):
    import subprocess
    import sys

    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    code = (
        "import sys\nfrom acquaint import tools\n"
        "for j in range(10):\n"
        f"    tools.ask_add('ada-lovelace', 'Ask ' + sys.argv[1] + '-' + str(j), sender='me', to='ada-lovelace', ref='{REF}', at='{T0}', data_dir={data!r})\n"
    )
    here = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}  # this checkout
    procs = [subprocess.Popen([sys.executable, "-c", code, str(i)], env=here) for i in range(4)]
    assert [p.wait(timeout=120) for p in procs] == [0, 0, 0, 0]
    rows = tools.asks("ada-lovelace", data_dir=data)["asks"]
    assert len(rows) == 40 and len({r["id"] for r in rows}) == 40


def test_a_stale_lock_is_broken_and_a_live_one_is_waited_for(tmp_path):
    import time

    from acquaint.asks import ledger_lock
    from acquaint.store import Entity, Store

    store = Store(tmp_path / "data")
    store["people/ada-lovelace"] = {"PROFILE.md": "---\nname: Ada\n---\n"}
    ada = Entity(store, "people/ada-lovelace")
    lock = tmp_path / "data" / "people" / "ada-lovelace" / ".asks.yaml.lock"
    lock.write_text("")  # a file left by a writer that is gone holds nothing: the system lock died with it
    old = time.time() - 3600
    os.utime(lock, (old, old))
    with ledger_lock(ada, "asks.yaml", timeout=1):
        pass
    with ledger_lock(ada, "asks.yaml", timeout=1):  # held by a live writer: the other one waits, then says so
        with pytest.raises(AcquaintError, match="being written by someone else"):
            with ledger_lock(ada, "asks.yaml", timeout=0.1):
                pass


# --- conversations for action: phase, dates, whose move, rows from sent records (#124) -------------

from acquaint.asks import (  # noqa: E402
    PHASE_STATE,
    ask_view,
    asks_from_sent,
    migrate_asks,
    move_ask,
    propose_from_sent,
    whose_move,
)


def test_a_request_walks_its_conversation_and_the_next_move_follows():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send the numbers")
    assert (row["phase"], row["next"]) == ("requested", "ada-lovelace")
    move_ask(row, phase="countered", anchor=T0, by="ada-lovelace")
    assert (row["state"], row["next"]) == ("open", "me")
    move_ask(row, phase="promised", anchor=T0, by="me")
    assert row["next"] == "ada-lovelace"
    move_ask(row, phase="delivered", anchor=T0, by="ada-lovelace")
    assert row["next"] == "me"  # the operator, who asked, declares it satisfied
    move_ask(row, phase="satisfied", anchor=T0, by="me")
    assert (row["state"], row["next"]) == ("answered", "nobody")
    assert [h.get("phase") for h in row["history"]] == ["requested", "countered", "promised", "delivered", "satisfied"]


def test_a_promise_waits_on_the_one_who_promised_then_on_the_one_it_serves():
    row = new_ask([], sender="ada-lovelace", to="me", ref=REF, at=T0, ask="I will send the deck", kind="promise")
    assert (row["phase"], whose_move(row)) == ("promised", "ada-lovelace")
    move_ask(row, phase="delivered", anchor=T0, by="ada-lovelace")
    assert whose_move(row) == "me"


def test_only_the_operator_ends_an_ask_unsatisfied_and_only_the_customer_declares_it_satisfied():
    row = new_ask([], sender="ada-lovelace", to="me", ref=REF, at=T0, ask="Review the draft")
    with pytest.raises(AcquaintError, match="only the operator"):
        move_ask(dict(row), phase="withdrawn", anchor=T0, by="ada-lovelace")
    move_ask(row, phase="delivered", anchor=T0, by="me")
    with pytest.raises(AcquaintError, match="only ada-lovelace"):
        move_ask(dict(row, history=list(row["history"])), phase="satisfied", anchor=T0, by="me")
    with pytest.raises(AcquaintError, match="a timer"):
        move_ask(dict(row), phase="satisfied", anchor=T0, by="timer")  # a request, not a question
    question = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Which room?", kind="question")
    move_ask(question, phase="delivered", anchor=T0, by="ada-lovelace")
    move_ask(question, phase="satisfied", anchor="2026-11-06T09:00:00+01:00", by="timer")
    assert question["state"] == "answered" and question["history"][-1]["by"] == "timer"
    settle_ask(question, state="open", anchor="2026-11-06T10:00:00+01:00")  # the undo
    assert (question["phase"], question["next"]) == ("requested", "ada-lovelace")


def test_a_step_the_conversation_does_not_take_is_refused():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send the numbers")
    with pytest.raises(AcquaintError, match="moves to"):
        move_ask(row, phase="satisfied", anchor=T0, by="me")
    proposal = new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a", proposed=True)
    with pytest.raises(AcquaintError, match="proposal"):
        move_ask(proposal, phase="promised", anchor=T0, by="x")
    with pytest.raises(AcquaintError, match="open phase"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a", phase="satisfied")


def test_settling_a_row_with_a_phase_keeps_the_two_in_step():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send the numbers")
    settle_ask(row, state="declined", anchor=T0)
    assert row["phase"] == "declined" and PHASE_STATE[row["phase"]] == row["state"]


def test_overdue_and_whose_move_are_computed_never_stored():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send the numbers",
                  respond_by="2026-11-05", complete_by={"date": "2026-11-10", "basis": "inferred"})  # fmt: skip
    assert row["respond_by"] == {"date": "2026-11-05", "basis": "stated"} and row["complete_by"]["basis"] == "inferred"
    assert ask_view(row, now="2026-11-05T23:00:00+01:00")["overdue"] is None  # a date runs to the end of its day
    assert ask_view(row, now="2026-11-06T09:00:00+01:00") == {"phase": "requested", "move": "ada-lovelace", "overdue": "respond_by"}
    move_ask(row, phase="promised", anchor=T0, by="ada-lovelace")
    assert ask_view(row, now="2026-11-06T09:00:00+01:00")["overdue"] is None
    assert ask_view(row, now="2026-11-11T09:00:00+01:00")["overdue"] == "complete_by"
    assert "overdue" not in row and "view" not in row
    with pytest.raises(AcquaintError, match="basis"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a", respond_by={"date": "2026-11-05", "basis": "guessed"})
    with pytest.raises(AcquaintError, match="a date"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a", respond_by="Friday")


def test_rows_from_before_phases_get_the_one_their_state_reads_as(tmp_path):
    old = [
        {"id": "a1", "kind": "request", "from": "me", "to": "x", "ref": REF, "at": T0, "ask": "a", "state": "open", "next": "x"},
        {"id": "a2", "kind": "promise", "from": "x", "to": "me", "ref": REF, "at": T0, "ask": "b", "state": "open", "next": "x"},
        {"id": "a3", "kind": "request", "from": "me", "to": "x", "ref": REF, "at": T0, "ask": "c", "state": "answered", "next": "nobody"},
        {"id": "a4", "kind": "request", "from": "me", "to": "x", "ref": REF, "at": T0, "ask": "d", "state": "superseded", "next": "nobody"},
    ]
    assert migrate_asks(old) == 3 and migrate_asks(old) == 0
    assert [r.get("phase") for r in old] == ["requested", "promised", "satisfied", None]


def test_ask_migrate_reports_then_writes(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, confirmed=True, data_dir=data)
    from acquaint.store import Store
    from acquaint.asks import write_asks
    from acquaint.store import Entity

    entity = Entity(Store(tmp_path), "people/ada-lovelace")
    rows = read_asks(entity)
    del rows[0]["phase"]
    write_asks(entity, rows)
    assert tools.ask_migrate(data_dir=data)["changed"] == {"ada-lovelace": 1}
    assert "phase" not in read_asks(entity)[0]  # a report only
    tools.ask_migrate("ada-lovelace", write=True, data_dir=data)
    assert read_asks(entity)[0]["phase"] == "requested"


def test_the_lint_names_a_phase_that_disagrees_with_its_state(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, confirmed=True, data_dir=data)
    from acquaint.asks import write_asks
    from acquaint.store import Entity, Store

    entity = Entity(Store(tmp_path), "people/ada-lovelace")
    rows = read_asks(entity)
    rows[0]["phase"] = "satisfied"
    write_asks(entity, rows)
    assert ("error", "asks.yaml", "phase-state-mismatch") in {p[:3] for p in ask_problems(entity, today="2026-11-04")}


SENT = {
    "id": "d7", "ref": "email:example/INBOX", "recipients": ["email:ada@example.org", "email:nobody@example.org"],
    "subject": "Q4 numbers", "intent": "Get the Q4 numbers before Friday", "expects_reply": True,
    "state": "sent", "state_at": "2026-11-03T10:15:00+01:00",
}  # fmt: skip


def test_a_sent_message_that_expects_a_reply_opens_an_awaited_reply_per_known_recipient():
    known = {"email:ada@example.org": "people/ada-lovelace"}
    proposals, unresolved = asks_from_sent(
        [SENT, {**SENT, "id": "d8", "expects_reply": False}, {**SENT, "id": "d9", "state": "ready"}],
        resolve=known.get,
    )
    assert unresolved == ["email:nobody@example.org"]
    [(entity, fields)] = proposals
    row = new_ask([], **fields)
    assert entity == "people/ada-lovelace" and row["source"] == "correspond:d7"
    assert (row["from"], row["to"], row["next"], row["proposed"]) == ("me", "ada-lovelace", "ada-lovelace", True)
    assert row["ask"] == "Get the Q4 numbers before Friday" and row["at"] == SENT["state_at"]
    long = asks_from_sent([{**SENT, "intent": "word " * 40}], resolve=known.get)[0][0][1]
    assert new_ask([], **long)["ask"].endswith("…")


def test_proposing_from_sent_records_reports_then_writes_once(tmp_path):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    store = Store(tmp_path)
    reads = []

    def read(since=None):
        reads.append(since)
        return [SENT]

    link = {"email:ada@example.org": "people/ada-lovelace"}.get
    dry = propose_from_sent(store, resolve=link, read=read, since=T0)
    assert reads == [T0] and len(dry["added"]) == 1 and tools.asks("ada-lovelace", data_dir=data)["asks"] == []
    propose_from_sent(store, resolve=link, read=read, write=True)
    again = propose_from_sent(store, resolve=link, read=read, write=True)
    assert again["added"] == [] and len(tools.asks("ada-lovelace", data_dir=data)["asks"]) == 1


def test_without_outbound_records_correspond_says_what_is_missing(monkeypatch):
    import sys
    import types

    from acquaint.asks import read_correspond_sent

    fake = types.ModuleType("correspond.tools")
    monkeypatch.setitem(sys.modules, "correspond.tools", fake)
    monkeypatch.setitem(sys.modules, "correspond", types.ModuleType("correspond"))
    sys.modules["correspond"].tools = fake
    with pytest.raises(AcquaintError, match="correspond#176"):
        read_correspond_sent()
    fake.drafts = lambda **kw: {"drafts": [dict(SENT, kw=kw)]}
    assert read_correspond_sent(since=T0)[0]["kw"] == {"state": "sent", "since": T0}  # promises need no expects_reply


def test_the_tools_show_the_view_and_take_phases_dates_and_the_sendlog_key(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send the numbers", sender="me", to="ada-lovelace", ref=REF, at=T0, confirmed=True,
                  respond_by="2026-11-05", complete_by="2026-11-10", inferred=["complete_by"], data_dir=data)  # fmt: skip
    out = tools.asks("ada-lovelace", overdue=True, now="2026-11-06T09:00:00+01:00", data_dir=data)
    [row] = out["asks"]
    assert row["view"]["overdue"] == "respond_by" and row["complete_by"]["basis"] == "inferred"
    assert tools.asks("ada-lovelace", overdue=True, now="2026-11-04T09:00:00+01:00", data_dir=data)["asks"] == []
    moved = tools.ask_move("ada-lovelace", "a1", phase="promised", anchor=T0, by="ada-lovelace", data_dir=data)
    assert moved["ask"]["phase"] == "promised" and "promised" in moved["summary"]
    with pytest.raises(AcquaintError, match="inferred"):
        tools.ask_add("ada-lovelace", "x", sender="me", to="ada-lovelace", ref=REF, at=T0, inferred=["send_by"], data_dir=data)
    said = tools.said_add("ada-lovelace", ref=REF, at=T0, readers=["ada-lovelace"], claims=["The numbers are late"],
                          sendlog="sends/k1", data_dir=data)  # fmt: skip
    assert said["said"]["sendlog"] == "sends/k1"


# --- review of #124: state wins over a stale phase, the CLI resolver, bad records, rejection ------


def test_a_phase_settled_away_by_an_older_reader_gives_way_to_its_state():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send it", complete_by="2026-11-05")
    row["state"] = "declined"  # an older acquaint settled it and kept the phase it did not know
    assert ask_view(row, now="2026-11-09T09:00:00+01:00") == {"phase": "declined", "move": "nobody", "overdue": None}
    with pytest.raises(AcquaintError, match="settle it"):
        move_ask(row, phase="delivered", anchor=T0, by="ada-lovelace")
    row["state"] = "superseded"
    assert ask_view(row)["phase"] is None
    with pytest.raises(AcquaintError, match="superseded"):
        move_ask(row, phase="promised", anchor=T0, by="ada-lovelace")


def test_only_the_one_asked_declines_and_only_the_performer_reneges_whatever_the_case():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send it")
    with pytest.raises(AcquaintError, match="who was asked"):
        move_ask(dict(row), phase="declined", anchor=T0, by="me")
    move_ask(row, phase="promised", anchor=T0, by="Ada-Lovelace")
    with pytest.raises(AcquaintError, match="who promised"):
        move_ask(dict(row, history=list(row["history"])), phase="reneged", anchor=T0, by="me")
    move_ask(row, phase="reneged", anchor=T0, by="ADA-LOVELACE")
    assert row["state"] == "withdrawn"


def test_a_malformed_due_date_is_a_malformed_row_not_a_broken_listing():
    good = new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a")
    bad = dict(new_ask([good], sender="me", to="x", ref=REF, at=T0, ask="b"), respond_by={"date": "2026-11-05T10:00"})
    assert [r["id"] for r in list_asks([good, bad])] == ["a1"]


def test_intents_that_count_as_many_words_are_cut_to_a_gist_and_a_bad_record_is_skipped(tmp_path):
    from acquaint.store import Store

    proposals, _ = asks_from_sent([{**SENT, "intent": "re-check " * 14}], resolve={"email:ada@example.org": "people/ada-lovelace"}.get)
    assert new_ask([], **proposals[0][1])["ask"].endswith("…")
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    bad = {**SENT, "id": "d9", "state_at": "2026-11-03T10:15:00"}  # no offset: cannot anchor a row
    got = propose_from_sent(Store(tmp_path), resolve={"email:ada@example.org": "people/ada-lovelace"}.get,
                            read=lambda since=None: [bad, SENT], write=True)  # fmt: skip
    assert len(got["added"]) == 1 and got["skipped"][0].startswith("correspond:d9 for ada-lovelace")
    assert got["added"][0]["key"] == "people/ada-lovelace"


def test_two_handles_of_one_person_propose_one_row_in_the_dry_run_too(tmp_path):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    both = {**SENT, "recipients": ["email:ada@example.org", "email:ada@example.net"]}
    link = lambda handle: "people/ada-lovelace"  # noqa: E731
    dry = propose_from_sent(Store(tmp_path), resolve=link, read=lambda since=None: [both])
    assert [r["id"] for r in dry["added"]] == ["a1"]


def test_a_rejected_proposal_is_never_proposed_again(tmp_path):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    link = {"email:ada@example.org": "people/ada-lovelace"}.get
    propose_from_sent(Store(tmp_path), resolve=link, read=lambda since=None: [SENT], write=True)
    tools.ask_settle("ada-lovelace", "a1", state="withdrawn", anchor=T0, note="not awaited", data_dir=data)
    again = propose_from_sent(Store(tmp_path), resolve=link, read=lambda since=None: [SENT], write=True)
    assert again["added"] == []
    with pytest.raises(AcquaintError, match="proposal"):
        tools.ask_add("ada-lovelace", "x", sender="me", to="ada-lovelace", ref=REF, at=T0, data_dir=data)
        tools.ask_settle("ada-lovelace", "a2", state="answered", anchor=T0, data_dir=data)


def test_asks_from_sent_through_the_tool_links_handles_as_resolve_does(tmp_path, monkeypatch):
    from acquaint import asks as asks_module
    from acquaint.records import dump_yaml

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    identities = dump_yaml({"identities": [{"platform": "email", "value": "ada@example.org", "source": "operator", "status": "active"}]})
    (tmp_path / "people" / "ada-lovelace" / "identities.yaml").write_text(identities, encoding="utf-8")
    monkeypatch.setattr(asks_module, "read_correspond_sent", lambda since=None: [SENT])
    dry = tools.asks_from_sent(data_dir=data)
    assert [r["key"] for r in dry["added"]] == ["people/ada-lovelace"] and dry["unresolved"] == ["email:nobody@example.org"]
    tools.asks_from_sent(write=True, data_dir=data)
    [row] = tools.asks("ada-lovelace", data_dir=data)["asks"]
    assert row["source"] == "correspond:d7" and row["proposed"]


@pytest.fixture
def correspond_answers(monkeypatch):
    """A correspond whose ``drafts`` answers as told; it need not be installed."""
    import sys
    import types

    def answer(**found):
        package, its_tools = types.ModuleType("correspond"), types.ModuleType("correspond.tools")
        its_tools.drafts = lambda **kw: found
        package.tools = its_tools
        monkeypatch.setitem(sys.modules, "correspond", package)
        monkeypatch.setitem(sys.modules, "correspond.tools", its_tools)

    return answer


@pytest.fixture
def ada_by_mail(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.remember("ada-lovelace", "email:ada@example.org", kind="identity", source="operator", data_dir=data)
    return data


def test_a_sent_record_that_cannot_be_read_is_named_and_the_others_still_open_a_row(ada_by_mail, correspond_answers):
    correspond_answers(ok=True, drafts=[SENT], unreadable=["dbad", "d, worse\n"])
    for write in (False, True):
        got = tools.asks_from_sent(write=write, data_dir=ada_by_mail)
        assert got["ok"] and [r["key"] for r in got["added"]] == ["people/ada-lovelace"]
        assert got["unreadable"] == ["dbad", "d, worse\n"]
        assert got["summary"].endswith("; correspond could not read 'dbad', 'd, worse\\n'")
        [warning] = got["warnings"]
        assert warning.startswith("correspond could not read 'dbad', 'd, worse\\n': this run opened no row from what is damaged")


@pytest.mark.parametrize(
    "damage, why",
    [
        ({"recipients": 5}, "its recipients are not a list"),
        ({"recipients": {"email:ada@example.org": 1}}, "its recipients are not a list"),
        ({"recipients": [5]}, "a recipient of it is no handle"),
        ({"promises": 5, "expects_reply": False}, "its promises are not a list"),
        ({"promises": [5], "expects_reply": False}, "a promise of it has no gist"),
        ({"promises": [{"gist": ""}], "expects_reply": False}, "a promise of it has no gist"),
        ({"state_at": None}, "it has no date"),
        ({"state_at": None, "sent": {"at": ""}}, "it has no date"),
        ({"state_at": None, "expects_reply": False, "promises": [{"gist": "Send it"}]}, "it has no date"),
        ({"ref": None}, "it has no ref"),
    ],
    ids=str,
)
def test_a_sent_record_with_a_damaged_field_is_named_and_the_others_still_open_a_row(ada_by_mail, correspond_answers, damage, why):
    correspond_answers(ok=True, drafts=[{**SENT, "id": "dbad", **damage}, SENT])
    for write in (False, True):
        got = tools.asks_from_sent(write=write, data_dir=ada_by_mail)
        assert got["ok"] and got["skipped"] == [f"correspond:dbad: {why}"]
        assert [r["source"] for r in got["added"]] == ["correspond:d7"]


@pytest.mark.parametrize(
    "damage, why",
    [
        ({"promises": 5}, "its promises are not a list"),
        ({"promises": "by Friday"}, "its promises are not a list"),
        ({"promises": [{}]}, "a promise of it has no gist"),
        ({"recipients": ["email:ada@example.org", 5]}, "a recipient of it is no handle"),
        ({"recipients": ["", "email:ada@example.org"]}, "a recipient of it is no handle"),
    ],
    ids=str,
)
def test_a_damaged_part_of_a_sent_record_is_named_and_its_other_parts_still_open_a_row(ada_by_mail, correspond_answers, damage, why):
    correspond_answers(ok=True, drafts=[{**SENT, **damage}])
    got = tools.asks_from_sent(data_dir=ada_by_mail)
    assert got["skipped"] == [f"correspond:d7: {why}"] and [r["source"] for r in got["added"]] == ["correspond:d7"]


def test_a_repaired_promise_of_a_sent_record_opens_its_own_row(ada_by_mail, correspond_answers):
    good = {"gist": "Send the deck"}
    for first in ({}, {"gist": "Book the room"}):
        correspond_answers(ok=True, drafts=[{**SENT, "expects_reply": False, "promises": [first, good]}])
        got = tools.asks_from_sent(write=True, data_dir=ada_by_mail)
        [added] = got["added"]
        assert added["source"] == ("correspond:d7/promise1" if first else "correspond:d7/promise2")


def test_a_recipient_that_is_no_handle_counts_as_unlinked(ada_by_mail, correspond_answers):
    correspond_answers(ok=True, drafts=[{**SENT, "recipients": ["email:ada@example.org", 5]}])
    got = tools.asks_from_sent(strict=True, data_dir=ada_by_mail)
    assert got["unresolved"] == ["5"] and got["outcome"] == "unlinked" and len(got["added"]) == 1


def test_a_sent_record_is_dated_from_its_send_and_may_name_it_by_key():
    ada = {"email:ada@example.org": "people/ada-lovelace"}.get
    for sent, at in (("20261103T0915-ab12", SENT["state_at"]), ({"at": "2026-11-02T09:00:00+00:00"}, "2026-11-02T09:00:00+00:00")):
        [(_, fields)], _ = asks_from_sent([5, {**SENT, "sent": sent}], resolve=ada)
        assert fields["at"] == at


def test_the_id_of_a_damaged_record_stays_on_one_short_line(ada_by_mail, correspond_answers):
    correspond_answers(ok=True, drafts=[{**SENT, "id": "a\nb" + "c" * 900, "recipients": 5}])
    [line] = tools.asks_from_sent(data_dir=ada_by_mail)["skipped"]
    assert "\n" not in line and len(line) < 400


def test_an_answer_without_a_list_of_records_is_an_error(ada_by_mail, correspond_answers):
    correspond_answers(ok=True, drafts=5)
    got = tools.asks_from_sent(data_dir=ada_by_mail)
    assert got["ok"] is False and "no list of sent records" in got["error"]


def test_one_of_each_damaged_sent_record_beside_a_good_one(ada_by_mail, correspond_answers):
    bad = [{**SENT, "id": "d1", "recipients": 5}, {**SENT, "id": "d2", "promises": 5, "state_at": "2026-11-02T10:15:00+01:00"}, {**SENT, "id": "d3", "state_at": None}]
    correspond_answers(ok=True, drafts=[*bad, 7, {**SENT, "id": None}, SENT])
    got = tools.asks_from_sent(data_dir=ada_by_mail)
    assert [line.split(": ")[0] for line in got["skipped"]] == [
        "correspond:d1", "correspond:d2", "correspond:d3", "correspond:?", "correspond:?"
    ]  # fmt: skip
    assert [r["source"] for r in got["added"]] == ["correspond:d2", "correspond:d7"], "the reply d2 awaits is still awaited"


def test_a_damaged_record_that_awaits_nothing_is_not_named(ada_by_mail, correspond_answers):
    quiet = {**SENT, "expects_reply": False}
    correspond_answers(ok=True, drafts=[{**quiet, "recipients": 5}, {**quiet, "state_at": None}, {**SENT, "state": "ready", "ref": None}])
    got = tools.asks_from_sent(data_dir=ada_by_mail)
    assert got["added"] == [] and got["skipped"] == []


def test_recipients_may_be_one_handle_or_a_tuple_of_them():
    known = {"email:ada@example.org": "people/ada-lovelace"}
    for recipients in ("email:ada@example.org", ("email:ada@example.org",)):
        proposals, _ = asks_from_sent([{**SENT, "recipients": recipients}], resolve=known.get)
        assert [entity for entity, _ in proposals] == ["people/ada-lovelace"]


def test_a_record_that_was_damaged_after_its_row_was_opened_is_not_called_unanswered(ada_by_mail, correspond_answers):
    correspond_answers(ok=True, drafts=[SENT])
    tools.asks_from_sent(write=True, data_dir=ada_by_mail)
    correspond_answers(ok=True, drafts=[], unreadable=[SENT["id"]])
    got = tools.asks_from_sent(write=True, data_dir=ada_by_mail)
    assert got["added"] == [] and got["unreadable"] == [SENT["id"]] and "this run" in got["warnings"][0]
    assert len(tools.asks("ada-lovelace", data_dir=ada_by_mail)["asks"]) == 1


def test_very_many_damaged_records_are_counted_not_listed_in_the_summary(ada_by_mail, correspond_answers):
    correspond_answers(ok=True, drafts=[], unreadable=[f"d{n}" for n in range(300)])
    got = tools.asks_from_sent(data_dir=ada_by_mail)
    assert len(got["unreadable"]) == 300 and len(got["warnings"]) == 1
    assert "'d4' and 295 more record(s)" in got["summary"] and len(got["summary"]) < 300


@pytest.mark.parametrize("unreadable, named", [(None, []), ("dbad", []), (5, []), ([7], ["7"])], ids=str)
def test_the_reader_names_records_as_text_or_none(correspond_answers, unreadable, named):
    from acquaint.asks import SentRecords, read_correspond_sent

    correspond_answers(ok=True, drafts=[SENT], unreadable=unreadable)
    found = read_correspond_sent()
    assert isinstance(found, SentRecords) and found == [SENT] and found.unreadable == named


def test_a_reader_of_ones_own_may_say_that_none_was_damaged(tmp_path):
    from acquaint.asks import SentRecords
    from acquaint.store import Store

    records = SentRecords([SENT])
    records.unreadable = None
    assert "unreadable" not in propose_from_sent(Store(tmp_path), resolve=lambda handle: None, read=lambda since=None: records)


@pytest.mark.parametrize("answer", [{}, {"unreadable": []}, {"unreadable": None}], ids=["an older correspond", "none", "null"])
def test_nothing_is_said_when_every_sent_record_was_read(tmp_path, correspond_answers, answer):
    correspond_answers(ok=True, drafts=[SENT], **answer)
    got = tools.asks_from_sent(data_dir=str(tmp_path))
    assert got["ok"] and got["records"] == 1
    assert not {"unreadable", "warnings"} & set(got) and "could not read" not in got["summary"]


def test_ask_migrate_leaves_a_ledger_with_nothing_to_change_alone_and_reports_an_unreadable_one(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.new("person", "Grace Hopper", data_dir=data)
    tools.ask_add("ada-lovelace", "Send it", sender="me", to="ada-lovelace", ref=REF, at=T0, confirmed=True, data_dir=data)
    ledger = tmp_path / "people" / "ada-lovelace" / "asks.yaml"
    before = ledger.stat().st_mtime_ns
    (tmp_path / "people" / "grace-hopper" / "asks.yaml").write_text("asks: [unclosed\n", encoding="utf-8")
    out = tools.ask_migrate(write=True, data_dir=data)
    assert out["changed"] == {} and "grace-hopper" in out["unreadable"] and ledger.stat().st_mtime_ns == before


@pytest.mark.parametrize(
    "intent",
    [
        ",".join("abcdefghijklmnopqrstuvwxyz"),
        "https://example.org/" + "/".join(f"p{i}" for i in range(30)),
        "​".join(["word"] * 40),
        "x" * 500,
        "a " * 300,
    ],
)
def test_a_gist_is_cut_from_any_text_and_the_cut_ends(intent):
    from acquaint.asks import MAX_CHARS, MAX_WORDS, _shortened, _words

    out = _shortened(intent)
    assert _words(out) <= MAX_WORDS and len(out) <= MAX_CHARS


def test_reopening_a_settled_request_goes_back_to_requested_and_waits_on_the_one_asked():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send it")
    move_ask(row, phase="promised", anchor=T0, by="ada-lovelace")
    move_ask(row, phase="delivered", anchor=T0, by="ada-lovelace")
    settle_ask(row, state="answered", anchor=T0)
    settle_ask(row, state="open", anchor=T0)
    assert (row["phase"], row["next"]) == ("requested", "ada-lovelace") == (ask_view(row)["phase"], ask_view(row)["move"])


def test_a_recheck_keeps_a_next_move_set_by_hand():
    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Send it", next_move="grace-hopper")
    settle_ask(row, state="open", anchor=T0)
    assert row["next"] == "grace-hopper"


def test_a_due_date_written_by_hand_counts_and_a_rejected_proposal_cannot_be_confirmed():
    from acquaint.asks import confirm_ask

    row = new_ask([], sender="me", to="x", ref=REF, at=T0, ask="a", proposed=True)
    row["respond_by"] = "2026-11-05"
    assert list_asks([row]) and ask_view(row, now="2026-11-09T09:00:00+01:00")["overdue"] == "respond_by"
    settle_ask(row, state="withdrawn", anchor=T0)
    with pytest.raises(AcquaintError, match="rejected"):
        confirm_ask(row, anchor=T0)


def test_a_round_goes_on_when_correspond_keeps_no_outbound_records(tmp_path, monkeypatch):
    from acquaint import asks as asks_module

    def missing(since=None):
        raise AcquaintError("this correspond keeps no outbound records yet")

    monkeypatch.setattr(asks_module, "read_correspond_sent", missing)
    got = tools.asks_from_sent(data_dir=str(tmp_path))
    assert got["ok"] is False and "outbound records" in got["error"]


def test_a_sent_record_without_recipients_is_reported_and_a_failed_listing_is_an_error(tmp_path, monkeypatch):
    from acquaint import asks as asks_module
    from acquaint.store import Store

    chat = {**SENT, "id": "d8", "recipients": []}
    got = propose_from_sent(Store(tmp_path), resolve=lambda h: None, read=lambda since=None: [chat])
    assert got["skipped"] == ["correspond:d8: no named recipients"]

    class Tools:
        @staticmethod
        def drafts(**kw):
            return {"ok": False, "summary": "the drafts store is unreadable"}

    import sys
    import types

    package = types.ModuleType("correspond")  # correspond need not be installed
    package.tools = Tools
    monkeypatch.setitem(sys.modules, "correspond", package)
    monkeypatch.setitem(sys.modules, "correspond.tools", Tools)
    with pytest.raises(AcquaintError, match="unreadable"):
        asks_module.read_correspond_sent()
    out = tools.asks_from_sent(data_dir=str(tmp_path))
    assert out["ok"] is False and "unreadable" in out["summary"]


# --------------------------------------------- inbound requests, promises, registers (#127)


def _me(tmp_path, *addresses):
    """The operator's record, with their email addresses (an inbound email is one-to-one
    only when it was to one of them)."""
    from acquaint.records import dump_yaml

    if (tmp_path / "people" / "me-myself").exists():
        return
    tools.new("person", "Me Myself", data_dir=str(tmp_path))
    profile = tmp_path / "people" / "me-myself" / "PROFILE.md"
    profile.write_text(profile.read_text().replace("---\n", "---\noperator: true\n", 1))
    found = [{"platform": "email", "value": a, "source": "operator", "status": "active"}
             for a in addresses or ("me@example.org",)]  # fmt: skip
    (tmp_path / "people" / "me-myself" / "identities.yaml").write_text(
        dump_yaml({"identities": found}), encoding="utf-8"
    )


def _person(tmp_path, slug="ada-lovelace", name="Ada Lovelace", address="ada@example.org"):
    from acquaint.records import dump_yaml

    _me(tmp_path)
    tools.new("person", name, data_dir=str(tmp_path))
    identities = dump_yaml({"identities": [{"platform": "email", "value": address, "source": "operator", "status": "active"}]})
    (tmp_path / "people" / slug / "identities.yaml").write_text(identities, encoding="utf-8")


def _item(text, *, mid="m1", address="ada@example.org", **author):
    message = {
        "id": mid, "conversation": {"ref": "email:example/INBOX"}, "sent_at": T0, "text": text,
        # as correspond's mail adapter gives them: to the operator alone (#133)
        "native": {"to": ["me@example.org"], "cc": []},
        # as correspond's ChannelIdentity.to_dict() gives it: address is "<channel>:<handle or id>"
        "author": {"channel": "email", "native_id": address, "handle": address, "display_name": None,
                   "is_bot": False, "is_self": False, "authority": None, "address": f"email:{address}", **author},
    }  # fmt: skip
    return {"key": f"requests/demo/{mid}", "queued_at": T0, "message": message}


def test_the_request_detector_reaches_the_precision_that_lets_it_write():
    from acquaint.asks import MIN_CASES, MIN_PRECISION, detect_request, request_cases, score_detector

    score = score_detector(detect_request, request_cases())
    assert score["cases"] >= MIN_CASES and score["precision"] >= MIN_PRECISION, score
    assert detect_request("Please find attached the minutes.") is None
    assert detect_request("> Could you send it?\nDone.") is None  # quoted: not asked now
    assert detect_request("Hi,\nPourriez-vous relire le devis ?\nMerci") == "Pourriez-vous relire le devis ?"


def test_a_message_that_asks_the_operator_opens_an_owed_reply_once(tmp_path):
    import json

    _person(tmp_path)
    data = str(tmp_path)
    payload = json.dumps({"rule": {"name": "requests"}, "items": [
        _item("Could you send the Q4 numbers by Friday?"),
        _item("Thanks, see you tomorrow.", mid="m2"),
        _item("Can you review it?", mid="m3", address="nobody@example.org"),
        _item("Can you check this?", mid="m4", is_self=True),
    ]})  # fmt: skip
    dry = tools.asks_from_inbound(payload, data_dir=data)
    assert [r["key"] for r in dry["added"]] == ["people/ada-lovelace"] and dry["unresolved"] == ["email:nobody@example.org"]
    assert tools.asks("ada-lovelace", data_dir=data)["asks"] == []
    tools.asks_from_inbound(payload, write=True, data_dir=data)
    again = tools.asks_from_inbound(payload, write=True, data_dir=data)
    [row] = tools.asks("ada-lovelace", data_dir=data)["asks"]
    assert again["added"] == [] and row["proposed"]
    assert (row["from"], row["to"], row["next"], row["kind"]) == ("ada-lovelace", "me", "me", "request")
    assert row["ask"] == "answer ada-lovelace's request (email)"  # none of their words is kept
    assert row["source"] == "correspond-in:email:example/INBOX#m1"


def test_a_detector_below_the_bar_writes_nothing(tmp_path):
    from acquaint.asks import propose_from_inbound
    from acquaint.store import Store

    _person(tmp_path)
    eager = lambda text: text or None  # noqa: E731 - calls everything a request
    with pytest.raises(AcquaintError, match="precision"):
        propose_from_inbound(Store(tmp_path), [_item("Thanks!")], resolve=lambda h: "people/ada-lovelace",
                             detect=eager, write=True)  # fmt: skip
    few = [{"text": "Could you send it?", "request": True}]
    with pytest.raises(AcquaintError, match="at least"):
        propose_from_inbound(Store(tmp_path), [], resolve=lambda h: None, cases=few, write=True)
    assert propose_from_inbound(Store(tmp_path), [], resolve=lambda h: None, cases=few)["score"]["cases"] == 1


def test_a_cases_file_replaces_the_shipped_set(tmp_path):
    from acquaint.asks import request_cases

    path = tmp_path / "cases.yaml"
    path.write_text("cases:\n- {text: 'Could you?', request: true}\n", encoding="utf-8")
    assert request_cases(str(path)) == [{"text": "Could you?", "request": True}]
    path.write_text("cases: [{text: 1}]\n", encoding="utf-8")
    with pytest.raises(AcquaintError, match="list of"):
        request_cases(str(path))


def test_a_promise_in_a_sent_message_opens_a_promise_row_per_recipient():
    known = {"email:ada@example.org": "people/ada-lovelace"}
    record = {**SENT, "id": "d5", "expects_reply": False,
              "promises": [{"gist": "Send the deck on Friday", "complete_by": "2026-11-06"}, {"x": 1}]}  # fmt: skip
    proposals, _ = asks_from_sent([record], resolve=known.get)
    [(entity, fields)] = proposals
    row = new_ask([], **fields)
    assert (row["kind"], row["from"], row["to"], row["next"]) == ("promise", "me", "ada-lovelace", "me")
    assert row["source"] == "correspond:d5/promise1" and row["complete_by"] == {"date": "2026-11-06", "basis": "inferred"}
    both = asks_from_sent([{**record, "expects_reply": True}], resolve=known.get)[0]
    assert [f["kind"] for _, f in both] == ["request", "promise"]


def test_a_row_kept_in_a_register_reads_its_phase_from_there_and_is_never_moved_here():
    from acquaint.asks import ask_view, move_ask

    row = new_ask([], sender="me", to="ada-lovelace", ref=REF, at=T0, ask="Approve the budget",
                  register="askafter:AA-12")  # fmt: skip
    assert row["register"] == "askafter:AA-12"
    said = {"AA-12": "promised"}
    view = ask_view(row, now=T0, registers={"askafter": said.get})
    assert (view["phase"], view["move"], view["register"]["code"]) == ("promised", "ada-lovelace", "AA-12")
    assert ask_view(row, now=T0, registers={"askafter": lambda code: "answered"})["phase"] == "satisfied"
    lost = ask_view(row, now=T0, registers={})
    assert (lost["phase"], lost["move"]) == (None, "unknown") and "no reader" in lost["register"]["error"]
    broken = ask_view(row, now=T0, registers={"askafter": lambda code: 1 / 0})
    assert "ZeroDivisionError" in broken["register"]["error"]
    with pytest.raises(AcquaintError, match="register"):
        settle_ask(row, state="answered", anchor=T0)
    with pytest.raises(AcquaintError, match="register"):
        move_ask(row, phase="promised", anchor=T0, by="ada-lovelace")
    with pytest.raises(AcquaintError, match="register is"):
        new_ask([], sender="me", to="x", ref=REF, at=T0, ask="y", register="no code")


def test_the_asks_tool_reads_registers_named_in_the_config(tmp_path, monkeypatch):
    import sys
    import types

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Approve the budget", sender="me", to="ada-lovelace", ref=REF, at=T0,
                  confirmed=True, register="askafter:AA-12", data_dir=data)  # fmt: skip
    module = types.ModuleType("fake_register")
    module.phase = lambda code: "delivered" if code == "AA-12" else None
    monkeypatch.setitem(sys.modules, "fake_register", module)
    config = tmp_path / "config"
    (config / "acquaint").mkdir(parents=True)
    (config / "acquaint" / "config.toml").write_text('[registers]\naskafter = "fake_register:phase"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("APPDATA", str(config))  # where Windows keeps it
    [row] = tools.asks("ada-lovelace", data_dir=data)["asks"]
    assert row["view"]["phase"] == "delivered" and row["view"]["move"] == "me"
    module.phase = lambda code: "satisfied"  # the register closed it: no longer listed as open
    assert tools.asks("ada-lovelace", open_only=True, data_dir=data)["asks"] == []


# ------------------------------------------------------------- review round 1 of #127


def test_a_request_in_a_shared_space_or_a_bad_item_opens_nothing(tmp_path):
    import json

    _person(tmp_path)
    data = str(tmp_path)
    shared = _item("Could you send the slides?", mid="m5")
    shared["message"]["conversation"] = {"ref": "slack:T1/G1", "kind": "group"}
    out = tools.asks_from_inbound(json.dumps({"items": [shared, 1]}), data_dir=data)
    assert out["added"] == [] and out["skipped"] == ["item 1: not a message"]
    with pytest.raises(AcquaintError, match="list"):
        tools.asks_from_inbound(json.dumps({"items": "nope"}), data_dir=data)


def test_a_request_in_a_channel_may_be_a_direct_message_so_it_is_listed_not_dropped(tmp_path):
    import json

    _person(tmp_path)
    dm = _item("Could you send the slides?", mid="m6")
    dm["message"]["conversation"] = {"ref": "slack:T1/D1", "kind": "channel"}  # correspond's kind for a Slack DM too
    out = tools.asks_from_inbound(json.dumps([dm]), data_dir=str(tmp_path))
    assert out["added"] == [] and len(out["skipped"]) == 1 and "direct message" in out["skipped"][0]


def test_a_handle_without_a_correspond_address_is_built_from_its_channel(tmp_path):
    import json

    _person(tmp_path)
    item = _item("Could you send the slides?")
    del item["message"]["author"]["address"]
    out = tools.asks_from_inbound(json.dumps([item]), data_dir=str(tmp_path))
    assert [r["key"] for r in out["added"]] == ["people/ada-lovelace"]


def test_the_round_cannot_add_a_second_row_for_a_proposed_message(tmp_path):
    import json

    _person(tmp_path)
    data = str(tmp_path)
    tools.asks_from_inbound(json.dumps([_item("Could you send the slides?")]), write=True, data_dir=data)
    with pytest.raises(AcquaintError, match="ask-confirm"):
        tools.ask_add("ada-lovelace", "Send the slides", sender="ada-lovelace", to="me", ref="email:example/INBOX",
                      at=T0, data_dir=data)  # fmt: skip
    tools.ask_add("ada-lovelace", "Send it", sender="me", to="ada-lovelace", ref=REF, at=T0, source="note:1",
                  data_dir=data)  # fmt: skip
    with pytest.raises(AcquaintError, match="already records"):
        tools.ask_add("ada-lovelace", "Send it again", sender="me", to="ada-lovelace", ref=REF, at=T0,
                      source="note:1", data_dir=data)  # fmt: skip


def test_a_request_in_a_workspace_opens_nothing_and_one_in_a_chat_or_a_thread_is_listed(tmp_path):
    import json

    _person(tmp_path)
    items = []
    for n, kind in enumerate(("workspace", "chat", "thread")):
        item = _item("Could you send the slides?", mid=f"k{n}")
        item["message"]["conversation"] = {"ref": f"slack:T1/C{n}", "kind": kind}
        items.append(item)
    out = tools.asks_from_inbound(json.dumps(items), data_dir=str(tmp_path))
    assert out["added"] == [] and len(out["skipped"]) == 2, out
    assert "a chat" in out["skipped"][0] and "a thread" in out["skipped"][1], out


def test_one_message_is_one_row_whatever_the_spelling_of_its_time_or_sender_and_in_either_order(tmp_path):
    import json
    from datetime import datetime

    _person(tmp_path)
    data = str(tmp_path)
    tools.asks_from_inbound(json.dumps([_item("Could you send the slides?")]), write=True, data_dir=data)
    as_utc = datetime.fromisoformat(T0.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    for sender in ("people/ada-lovelace", "Ada-Lovelace", "Ada Lovelace"):
        with pytest.raises(AcquaintError, match="ask-confirm"):
            tools.ask_add("ada-lovelace", "Send the slides", sender=sender, to="me", ref="email:example/INBOX",
                          at=as_utc, data_dir=data)  # fmt: skip
    # the other order: the round's row first, then the inbound rule proposes nothing more
    other = tmp_path / "other"
    other.mkdir()
    _person(other)
    tools.ask_add("ada-lovelace", "Send the slides", sender="Ada Lovelace", to="me", ref="email:example/INBOX",
                  at=as_utc, data_dir=str(other))  # fmt: skip
    out = tools.asks_from_inbound(json.dumps([_item("Could you send the slides?")]), write=True, data_dir=str(other))
    assert out["added"] == [], out


def test_a_detector_that_finds_almost_nothing_cannot_write(tmp_path):
    from acquaint.asks import propose_from_inbound
    from acquaint.store import Store

    _person(tmp_path)
    shy = lambda text: text if text == "Could you send me the Q4 numbers by Friday?" else None  # noqa: E731
    with pytest.raises(AcquaintError, match="finding at least"):
        propose_from_inbound(Store(tmp_path), [_item("Hi")], resolve=lambda h: None, detect=shy, write=True)


def test_a_register_row_is_never_flagged_unchecked(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Approve the budget", sender="me", to="ada-lovelace", ref=REF,
                  at="2025-01-01T10:00:00+00:00", confirmed=True, register="askafter:AA-12", data_dir=data)  # fmt: skip
    found = tools.lint(data_dir=data)
    assert found["checked"] and not any(w["rule"] == "ask-unchecked" for w in found["warnings"]), found["text"]
    tools.ask_add("ada-lovelace", "Send the slides", sender="me", to="ada-lovelace", ref=REF,
                  at="2025-01-02T10:00:00+00:00", confirmed=True, data_dir=data)  # fmt: skip
    assert any(w["rule"] == "ask-unchecked" for w in tools.lint(data_dir=data)["warnings"])  # the check still runs


# ------------------------------------------------------------------ the leftovers of #127 (#133)


def test_correspond_says_who_a_conversation_is_between_and_acquaint_follows(tmp_path):
    import json

    _person(tmp_path)
    one = _item("Could you send the slides?", mid="m7")
    one["message"]["conversation"] = {"ref": "slack:T1/D1", "kind": "channel", "audience": "one"}
    group = _item("Could you send the slides?", mid="m8")
    group["message"]["conversation"] = {"ref": "slack:T1/C1", "kind": "channel", "audience": "group"}
    unknown = _item("Could you send the slides?", mid="m9")
    unknown["message"]["conversation"] = {"ref": "slack:T1/C2", "kind": "channel", "audience": "unknown"}
    out = tools.asks_from_inbound(json.dumps([one, group, unknown]), data_dir=str(tmp_path))
    assert [r["key"] for r in out["added"]] == ["people/ada-lovelace"]  # the one-to-one request is proposed
    assert len(out["skipped"]) == 1 and "m9" in out["skipped"][0]  # a group is dropped; only the unsure one is listed


def test_a_promise_date_a_sent_record_gives_without_a_basis_is_inferred():
    record = {**SENT, "promises": [{"gist": "Send the numbers", "complete_by": {"date": "2026-11-14"}}]}
    rows = asks_from_sent([record], resolve={"email:ada@example.org": "people/ada-lovelace"}.get)[0]
    promise = next(f for _, f in rows if f["kind"] == "promise")
    assert promise["complete_by"] == {"date": "2026-11-14", "basis": "inferred"}
    stated = {**record, "promises": [{"gist": "Send", "complete_by": {"date": "2026-11-14", "basis": "stated"}}]}
    rows = asks_from_sent([stated], resolve={"email:ada@example.org": "people/ada-lovelace"}.get)[0]
    assert next(f for _, f in rows if f["kind"] == "promise")["complete_by"]["basis"] == "stated"


def test_a_signed_quote_header_needs_its_third_line_before_it_cuts_the_text():
    from acquaint.asks import _own_text

    plain = "Could you send it?\nFrom: Monday\nDate: the 3rd\nthanks"
    assert _own_text(plain) == plain  # two lines of the sender's own words are not a quoted header
    quoted = "Thanks.\nFrom: Ada\nSent: Monday\nTo: Me\nSubject: x\nCould you send it?"
    assert _own_text(quoted) == "Thanks."


def test_a_greeting_that_announces_an_absence_is_not_read_as_about_one():
    from acquaint.asks import detect_request

    assert detect_request("Hi, on Monday I am out of the office.\nCould you contact Bob?") is None
    assert detect_request("Hello, for now I'm out of office.\nCould you contact Bob?") is None
    assert detect_request("Dear Ada, re the out of office rota.\nCould you send me the dates?")


# ------------------------------------------------------------------ #133, the rest


def test_an_email_with_others_on_cc_or_no_recipients_opens_no_row(tmp_path):
    import json

    _person(tmp_path)
    cc = _item("Could you send the slides?", mid="c1")
    cc["message"]["native"] = {"to": ["me@example.org"], "cc": "bo@example.org, cy@example.org"}
    bare = _item("Could you send the slides?", mid="c2")
    del bare["message"]["native"]
    signal = _item("Could you send the slides?", mid="c3")
    del signal["message"]["native"]
    signal["message"]["conversation"] = {"ref": "signal:+1555", "kind": "person"}
    signal["message"]["author"] = {**signal["message"]["author"], "channel": "email"}
    out = tools.asks_from_inbound(json.dumps([cc, bare, signal]), data_dir=str(tmp_path))
    assert [r["key"] for r in out["added"]] == ["people/ada-lovelace"]  # the one-to-one kind
    assert [k.split("#")[1].split(":")[0] for k in out["skipped"]] == ["c1", "c2"]  # both listed
    assert "several people" in out["skipped"][0] and "nothing says who else" in out["skipped"][1]


def test_the_operator_s_own_addresses_decide_who_an_email_was_to(tmp_path):
    import json

    _me(tmp_path, "me@example.org", "Me@Example.NET")
    _person(tmp_path)
    data = str(tmp_path)
    aliased = _item("Could you send the slides?", mid="o1")
    aliased["message"]["native"] = {"to": ["me@example.org"], "cc": ["me@example.net", "ada@example.org"]}
    # as correspond's mail adapter builds it: an address conversation under a folder
    aliased["message"]["conversation"] = {"ref": "email:example/INBOX/ada@example.org", "kind": "address",
                                          "audience": "unknown", "parent": "email:example/INBOX"}
    bcc = _item("Could you send the slides?", mid="o2")
    bcc["message"]["native"] = {"to": ["someone@example.org"], "cc": []}
    listed = _item("Could you send the slides?", mid="o3")
    listed["message"]["native"] = {"to": ["me@example.org"], "list_id": "<team.example.org>"}
    out = tools.asks_from_inbound(json.dumps([aliased, bcc, listed]), data_dir=data)
    assert len(out["added"]) == 1 and "o1" in out["added"][0]["source"]
    assert ["o2" in out["skipped"][0], "o3" in out["skipped"][1]] == [True, True]


def test_a_withdrawn_row_the_register_reopens_waits_on_whom_the_register_says(tmp_path, monkeypatch):
    data, _ = _registered(tmp_path, monkeypatch, "promised", confirmed=False)
    tools.ask_settle("ada-lovelace", "a1", state="withdrawn", anchor="2026-11-04", data_dir=data)
    [row] = tools.asks("ada-lovelace", on="them", data_dir=data)["asks"]  # promised: ada performs
    assert row["id"] == "a1"


def test_strict_makes_an_unlinked_author_a_failing_exit(tmp_path):
    import json

    from acquaint.render import exit_code

    _person(tmp_path)
    stranger = _item("Could you send the slides?", mid="s1", address="nobody@example.org")
    loose = tools.asks_from_inbound(json.dumps([stranger]), data_dir=str(tmp_path))
    assert loose["unresolved"] and exit_code(loose) == 0  # a correspond rule's batch drains
    strict = tools.asks_from_inbound(json.dumps([stranger]), strict=True, data_dir=str(tmp_path))
    assert strict["outcome"] == "unlinked" and exit_code(strict) == 5
    ok = tools.asks_from_inbound(json.dumps([_item("Could you send it?", mid="s2")]), strict=True,
                                 data_dir=str(tmp_path))  # fmt: skip
    assert "outcome" not in ok and exit_code(ok) == 0


def _registered(tmp_path, monkeypatch, phase, *, confirmed=True):
    import sys
    import types

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Approve the budget", sender="me", to="ada-lovelace", ref=REF, at=T0,
                  confirmed=confirmed, register="askafter:AA-12", data_dir=data)  # fmt: skip
    calls = []
    module = types.ModuleType("fake_register_133")
    module.phase = lambda code: calls.append(code) or phase
    monkeypatch.setitem(sys.modules, "fake_register_133", module)
    config = tmp_path / "config"
    (config / "acquaint").mkdir(parents=True, exist_ok=True)
    (config / "acquaint" / "config.toml").write_text('[registers]\naskafter = "fake_register_133:phase"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("APPDATA", str(config))
    return data, calls


def test_on_me_follows_the_register_s_move_and_reads_each_code_once(tmp_path, monkeypatch):
    # stored: waiting on ada; the register says delivered, so the move is the operator's
    data, calls = _registered(tmp_path, monkeypatch, "delivered")
    [row] = tools.asks("ada-lovelace", on="me", data_dir=data)["asks"]
    assert row["view"]["move"] == "me"
    assert calls == ["AA-12"]  # listed and viewed: one read
    assert tools.asks("ada-lovelace", on="them", data_dir=data)["asks"] == []


def test_open_threads_and_the_digest_follow_the_register(tmp_path, monkeypatch):
    data, _ = _registered(tmp_path, monkeypatch, "satisfied")
    assert tools.asks("ada-lovelace", ref=REF, data_dir=data)["open_threads"] == []
    data2, _ = _registered(tmp_path / "b", monkeypatch, "delivered")
    (line,) = tools.asks("ada-lovelace", ref=REF, data_dir=data2)["open_threads"]
    assert "waiting on me" in line


# ------------------------------------------------------------------ #133, the lows of #143's review


def test_the_status_column_shows_the_register_s_phase_or_unknown(tmp_path, monkeypatch):
    import sys

    data, _ = _registered(tmp_path, monkeypatch, "delivered")
    [row] = tools.asks("ada-lovelace", data_dir=data)["asks"]
    line = tools._ask_line(row)
    assert " delivered " in line and "next: me" in line  # the register's, not the stored state

    def unreadable(code):
        raise OSError("the register is down")

    monkeypatch.setattr(sys.modules["fake_register_133"], "phase", unreadable)
    [row] = tools.asks("ada-lovelace", data_dir=data)["asks"]
    line = tools._ask_line(row)
    assert " unknown " in line and "next: unknown" in line  # never the stale stored phase


def test_a_request_skipped_for_want_of_the_operator_s_address_says_so_in_good_english(tmp_path):
    import json

    from acquaint.records import dump_yaml

    tools.new("person", "Ada Lovelace", data_dir=str(tmp_path))  # and no operator address recorded
    identities = dump_yaml({"identities": [{"platform": "email", "value": "ada@example.org",
                                            "source": "operator", "status": "active"}]})  # fmt: skip
    (tmp_path / "people" / "ada-lovelace" / "identities.yaml").write_text(identities, encoding="utf-8")
    item = _item("Could you send the slides?", mid="n1")
    item["message"]["native"] = {"to": ["me@example.org"]}
    item["message"]["conversation"] = {"ref": "email:example/INBOX/ada@example.org", "kind": "address",
                                       "audience": "unknown", "parent": "email:example/INBOX"}
    out = tools.asks_from_inbound(json.dumps([item]), data_dir=str(tmp_path))
    [skipped] = out["skipped"]
    assert "a request in an address" in skipped
    assert "no email address of the operator is recorded" in skipped


def test_a_recipient_list_that_parses_only_partly_says_nothing(tmp_path):
    from acquaint.asks import _recipients

    assert _recipients({"native": {"to": "me@example.org, undisclosed-recipients:;"}}) is None
    assert _recipients({"native": {"to": "me@example.org, "}}) == ["me@example.org"]  # a trailing comma
    assert _recipients({"native": {"to": ["me@example.org,", ""]}}) == ["me@example.org"]
    assert _recipients({"native": {"to": ["Ada <ada@example.org>", "bo@example.org"]}}) == [
        "ada@example.org", "bo@example.org"]


def _promising(**changes):
    """A sent message that awaits a reply and holds two promises."""
    promises = [{"gist": "Send the deck", "complete_by": "2026-11-06"}, {"gist": "Book the room"}]
    return {**SENT, "recipients": ["email:ada@example.org"], "promises": promises, **changes}


@pytest.mark.parametrize("expects_reply", [True, False])
def test_every_promise_of_a_sent_message_is_kept_beside_the_reply_it_awaits(tmp_path, expects_reply):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    propose = functools.partial(
        propose_from_sent, Store(tmp_path), resolve=lambda handle: "people/ada-lovelace",
        read=lambda since=None: [_promising(expects_reply=expects_reply)],
    )  # fmt: skip
    expected = [("Get the Q4 numbers before Friday", "correspond:d7")] * expects_reply + [
        ("Send the deck", "correspond:d7/promise1"),
        ("Book the room", "correspond:d7/promise2"),
    ]
    assert [(r["ask"], r["source"]) for r in propose()["added"]] == expected
    assert [(r["ask"], r["source"]) for r in propose(write=True)["added"]] == expected
    assert propose(write=True)["added"] == [], "a second reading adds nothing"
    assert len(tools.asks("ada-lovelace", data_dir=data)["asks"]) == len(expected)


@pytest.mark.parametrize(
    "kind, added",
    [("request", ["promise", "promise"]), ("question", ["promise", "promise"]), ("offer", ["promise", "promise"]),
     ("promise", ["request"])],
)
@pytest.mark.parametrize("source", [None, "correspond:d7"])
def test_a_row_the_round_recorded_stands_for_its_own_kind_of_ask_only(tmp_path, kind, added, source):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Recorded by hand", sender="me", to="ada-lovelace", ref=SENT["ref"], at=SENT["state_at"],
                  kind=kind, source=source, confirmed=True, data_dir=data)  # fmt: skip
    got = propose_from_sent(Store(tmp_path), resolve=lambda handle: "people/ada-lovelace",
                            read=lambda since=None: [_promising()], write=True)  # fmt: skip
    assert [r["kind"] for r in got["added"]] == added
    said = [line.partition(", not proposed for ada-lovelace: a1 ")[0] for line in got["skipped"]]
    named = ["correspond:d7/promise1: a promise ('Send the deck')", "correspond:d7/promise2: a promise ('Book the room')"]
    assert said == (named if kind == "promise" else [])


@pytest.mark.parametrize("kind", ["offer", "request"])
def test_another_ask_in_the_words_of_a_promise_does_not_stand_for_it(tmp_path, kind):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send the deck", sender="me", to="ada-lovelace", ref=SENT["ref"], at=SENT["state_at"],
                  kind=kind, confirmed=True, data_dir=data)  # fmt: skip
    got = propose_from_sent(Store(tmp_path), resolve=lambda handle: "people/ada-lovelace",
                            read=lambda since=None: [_promising()], write=True)  # fmt: skip
    assert "Send the deck" in [r["ask"] for r in got["added"] if r["kind"] == "promise"]


def test_a_promise_recorded_by_hand_and_kept_is_not_named_again(tmp_path):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    for text in ("Send the deck", "Book the room"):
        tools.ask_add("ada-lovelace", text, sender="me", to="ada-lovelace", ref=SENT["ref"], at=SENT["state_at"],
                      kind="promise", confirmed=True, data_dir=data)  # fmt: skip
    tools.ask_settle("ada-lovelace", "a1", state="answered", anchor="2026-11-06T10:00:00+00:00", data_dir=data)
    got = propose_from_sent(Store(tmp_path), resolve=lambda handle: "people/ada-lovelace",
                            read=lambda since=None: [_promising()], write=True)  # fmt: skip
    assert [r["kind"] for r in got["added"]] == ["request"] and got["skipped"] == []


def test_the_same_message_under_another_record_id_is_not_proposed_twice(tmp_path):
    from acquaint.store import Store

    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    got = propose_from_sent(Store(tmp_path), resolve=lambda handle: "people/ada-lovelace",
                            read=lambda since=None: [_promising(), _promising(id="d8")], write=True)  # fmt: skip
    assert [r["source"] for r in got["added"]] == ["correspond:d7", "correspond:d7/promise1", "correspond:d7/promise2"]
    assert got["skipped"] == [], "the same promise, so there is nothing to add by hand"


@pytest.mark.parametrize("kind, added", [("request", 0), ("promise", 1)])
def test_a_promise_of_theirs_does_not_stand_for_what_the_same_message_asks(tmp_path, kind, added):
    import json

    _person(tmp_path)
    data = str(tmp_path)
    item = _item("I will send the slides. Could you send the Q4 numbers by Friday?")
    tools.ask_add("ada-lovelace", "Send the slides", sender="ada-lovelace", to="me", ref="email:example/INBOX",
                  at=T0, kind=kind, data_dir=data)  # fmt: skip
    out = tools.asks_from_inbound(json.dumps([item]), write=True, data_dir=data)
    assert [r["kind"] for r in out["added"]] == ["request"] * added
