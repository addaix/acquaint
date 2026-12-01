"""The conversation pack: thread, channel, asks, statements, decisions, and what it could not fetch."""

import pytest

from acquaint.asks import new_ask, new_said, write_asks, write_said
from acquaint.digests import new_digest, mark_digest
from acquaint.pack import compose_pack, list_local_decisions
from acquaint.store import AcquaintError

THREAD = "slack:example-org/1700000000.000100"
CHANNEL = "slack:example-org/C0EXAMPLE"
PUBLIC = {"ref": THREAD, "scope": "public", "complete": False, "readers": []}


def _reader(calls):
    data = {
        THREAD: {
            "ref": THREAD,
            "messages": [
                {"sent_at": "2026-11-03T10:00:00+01:00", "text": "Can you send Q4?", "author": {"id": "ada"}},
                {"sent_at": "2026-11-03T10:30:00+01:00", "text": "Working on it", "author": {"id": "me"}},
            ],
            "parent": CHANNEL,
        },
        CHANNEL: {
            "ref": CHANNEL,
            "messages": [{"sent_at": "2026-11-03T11:00:00+01:00", "text": "Standup at 9", "author": {"id": "ben"}}],
            "parent": None,
        },
    }

    def read(ref, *, since=None):
        calls.append((ref, since))
        return data[ref]

    return read


@pytest.fixture
def ada(store, put):
    ada = put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"})
    write_asks(ada, [
        new_ask([], sender="me", to="ada-lovelace", ref=THREAD, at="2026-11-03T09:00:00+01:00", ask="Send the Q4 numbers", recorded="2026-11-03"),
        {**new_ask([], sender="ada-lovelace", to="me", ref=THREAD, at="2026-11-03T10:00:00+01:00", ask="Review the plan", recorded="2026-11-03"), "id": "a2"},
    ])
    write_said(ada, [
        new_said([], ref=CHANNEL, at="2026-11-01T10:00:00+01:00", readers=["ada-lovelace"], claims=["The build is 20% faster"], rests_on=["measurement:bench-3"], recorded="2026-11-01"),
        {**new_said([], ref=CHANNEL, at="2026-11-02T10:00:00+01:00", readers=["ada-lovelace"], claims=["We ship Friday"], recorded="2026-11-02"), "id": "s2"},
    ])
    return ada


def test_the_pack_carries_thread_channel_asks_statements_and_the_send_time_marks(store, ada):
    calls = []
    pack = compose_pack(
        store, "people/ada-lovelace", ref=THREAD, conversation_reader=_reader(calls),
        audience_reader=lambda ref: PUBLIC, today="2026-11-04",
    )
    assert [m["text"] for m in pack["thread"]["messages"]] == ["Can you send Q4?", "Working on it"]
    assert calls == [(THREAD, None), (CHANNEL, "2026-11-03T10:30:00+01:00")]  # the channel since the thread's last message
    assert [m["text"] for m in pack["channel"]["messages"]] == ["Standup at 9"]
    assert pack["last_seen"] == {THREAD: "2026-11-03T10:30:00+01:00", CHANNEL: "2026-11-03T11:00:00+01:00"}
    assert [r["ask"] for r in pack["asks"]["on_me"]] == ["Review the plan"]
    assert [r["ask"] for r in pack["asks"]["on_them"]] == ["Send the Q4 numbers"]
    assert [r["id"] for r in pack["said"]] == ["s1", "s2"]
    assert pack["not_fetched"] == []
    assert "Ada Lovelace" in pack["brief"]["text"] and "nothing newer than 2026-11-03T10:30:00+01:00" in pack["text"]


def test_the_pack_says_what_it_could_not_fetch_and_never_guesses(store, ada):
    def broken(ref, *, since=None):
        raise ConnectionError("no network")

    pack = compose_pack(
        store, "people/ada-lovelace", ref=THREAD, conversation_reader=broken,
        audience_reader=lambda ref: PUBLIC, today="2026-11-04",
    )
    assert pack["thread"] is None and pack["channel"] is None and pack["last_seen"] == {}
    assert pack["not_fetched"] == [f"{THREAD}: ConnectionError: no network"]
    assert "### Not fetched" in pack["text"] and "Open asks: 1 waiting on me" in pack["text"]


def test_topic_narrows_the_statements(store, ada):
    pack = compose_pack(
        store, "people/ada-lovelace", ref=THREAD, topic="friday", conversation_reader=_reader([]),
        audience_reader=lambda ref: PUBLIC, today="2026-11-04",
    )
    assert [r["id"] for r in pack["said"]] == ["s2"]


def test_decisions_in_force_are_those_after_the_last_sweep_or_superseded(store, put, ada, tmp_path):
    adr = tmp_path / "decisions"
    adr.mkdir()
    (adr / "0001.md").write_text("---\ndate: 2026-10-01\nstatus: accepted\n---\n# Use YAML\n", encoding="utf-8")
    (adr / "0002.md").write_text("---\ndate: 2026-11-10\nstatus: accepted\n---\n# Ship Friday\n", encoding="utf-8")
    (adr / "0003.md").write_text("---\ndate: 2026-09-01\nstatus: superseded by 0002\n---\n# Old plan\n", encoding="utf-8")
    put(store, "projects/heron", meta={"name": "Heron", "decision_records": [str(adr), "https://example.org/adr"]})
    new_digest(ada, THREAD, today="2026-11-04")
    mark_digest(ada, THREAD, checked="2026-11-05T08:00:00+01:00")
    pack = compose_pack(
        store, "people/ada-lovelace", ref=THREAD, project="projects/heron", conversation_reader=_reader([]),
        audience_reader=lambda ref: PUBLIC, today="2026-11-12",
    )
    in_force = {d["title"]: d["superseded"] for d in pack["decisions"]["in_force"]}
    assert in_force == {"Ship Friday": False, "Old plan": True}  # "Use YAML" predates the sweep
    assert pack["decisions"]["pointers"] == [str(adr), "https://example.org/adr"]
    assert any("https://example.org/adr not listed" in n for n in pack["not_fetched"])


def test_a_project_without_decision_records_is_said_to_have_none(store, put, ada):
    put(store, "projects/heron", meta={"name": "Heron"})
    pack = compose_pack(
        store, "people/ada-lovelace", ref=THREAD, project="projects/heron", conversation_reader=_reader([]),
        audience_reader=lambda ref: PUBLIC, today="2026-11-12",
    )
    assert any("names no decision records" in n for n in pack["not_fetched"])


def test_the_tool_returns_a_pack_even_when_correspond_cannot_read(tmp_path):
    from acquaint import tools

    data = str(tmp_path / "data")
    tools.new("person", "Ada Lovelace", data_dir=data)
    tools.ask_add("ada-lovelace", "Send it", sender="me", to="ada-lovelace", ref="slack:x", at="2026-11-03T10:00:00+01:00", data_dir=data)
    out = tools.pack("ada-lovelace", "slack:not-a-ref", data_dir=data)
    assert out["ok"] and out["thread"] is None and out["not_fetched"]
    assert [r["ask"] for r in out["asks"]["on_them"]] == ["Send it"] and "part(s) not fetched" in out["summary"]


def test_the_default_decision_lister_refuses_what_is_not_a_folder():
    with pytest.raises(AcquaintError, match="not a local folder"):
        list_local_decisions("https://example.org/adr")
