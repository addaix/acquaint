"""The `fact` read verb: one field, by label, purpose and audience; a read log without the value; and the gate's scan for facts' values (#40)."""

import json

import pytest

from acquaint import tools
from acquaint.factread import read_fact
from acquaint.records import dump_yaml
from acquaint.store import AcquaintError

from test_brief_ceiling import ONLY_ADA, PUBLIC, _fixture
from test_disclosure_schema import ADA, TODAY

FACTS = {
    "schema": "acquaint/facts/v1",
    "facts": {
        "name.full": {"value": "Ada Lovelace", "label": "clear", "source": "operator", "recorded": "2026-11-09"},
        "titles.current": {"value": "Analyst", "label": "green", "source": "operator", "recorded": "2026-11-09", "review_by": "2026-01-01"},
        "phone.mobile": {"value": "+45 5550 1234", "label": "amber", "source": "operator", "recorded": "2026-11-09"},
        "passport.number": {"value": "X1234567", "label": "red", "source": "operator", "recorded": "2026-11-09"},
        "name.old": {"value": "Ada Byron", "label": "clear", "source": "operator", "recorded": "2020-01-01", "status": "proposed"},
    },
}


@pytest.fixture
def world(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/facts.yaml"] = dump_yaml(FACTS)
    return store


def _read(store, field, **kw):
    return read_fact(store, ADA, field, today=TODAY, **kw)


def test_clear_always_returns(world):
    out = _read(world, "name.full", least_clearance="clear", ceiling="world-readable")
    assert out["ok"] and out["value"] == "Ada Lovelace" and out["label"] == "clear" and out["source"] == "operator"


def test_green_needs_an_audience_at_or_above_involved(world):
    refused = _read(world, "titles.current", least_clearance="clear", ceiling="world-readable")
    assert not refused["ok"] and "green" in refused["refused"] and "world-readable" in refused["refused"] and refused["unlock"]
    given = _read(world, "titles.current", least_clearance="green", ceiling="involved readers")
    assert given["ok"] and given["value"] == "Analyst" and given["stale"] is True  # review_by has passed


def test_amber_needs_a_purpose_and_an_open_audience_or_the_operators_word(world):
    public = _read(world, "phone.mobile", least_clearance="clear", ceiling="world-readable", purpose="call her")
    assert not public["ok"] and "amber" in public["refused"]
    no_purpose = _read(world, "phone.mobile", least_clearance="amber", ceiling="named recipients")
    assert not no_purpose["ok"] and "purpose" in no_purpose["refused"]
    given = _read(world, "phone.mobile", least_clearance="amber", ceiling="named recipients", purpose="call her about the visit")
    assert given["ok"] and given["value"] == "+45 5550 1234"
    confirmed = _read(world, "phone.mobile", least_clearance="clear", ceiling="world-readable", purpose="call her", confirmed_by_operator=True)
    assert confirmed["ok"]


def test_red_is_never_returned_to_an_outgoing_audience_nor_to_an_unlisted_caller(world):
    for least in ("clear", "amber", "red"):
        out = _read(world, "passport.number", least_clearance=least, ceiling="x", purpose="p", caller="agent-1", confirmed_by_operator=True)
        assert not out["ok"] and "value" not in out
    allowed = _read(world, "passport.number", least_clearance="red", ceiling="the operator", purpose="p", caller="mine", red_callers=("mine",), outgoing=False)
    assert allowed["ok"] and allowed["value"] == "X1234567"
    outgoing = _read(world, "passport.number", least_clearance="red", ceiling="x", purpose="p", caller="mine", red_callers=("mine",), outgoing=True)
    assert not outgoing["ok"]


def test_a_fact_that_is_not_current_or_not_there_is_not_read(world):
    assert not _read(world, "name.old", least_clearance="red", ceiling="x")["ok"]
    missing = _read(world, "nope.nothing", least_clearance="red", ceiling="x")
    assert not missing["ok"] and missing.get("missing") is True


def test_amber_and_red_reads_are_logged_without_the_value_and_clear_ones_are_not(world):
    _read(world, "name.full", least_clearance="clear", ceiling="x", caller="a1")
    _read(world, "phone.mobile", least_clearance="amber", ceiling="named", purpose="call her", caller="a1")
    _read(world, "phone.mobile", least_clearance="clear", ceiling="world", purpose="call her", caller="a2")
    _read(world, "passport.number", least_clearance="red", ceiling="x", purpose="p", caller="a1")
    lines = [json.loads(line) for line in world[ADA].text("reads.jsonl").splitlines()]
    assert [(r["field"], r["result"], r["caller"]) for r in lines] == [
        ("phone.mobile", "ok", "a1"),
        ("phone.mobile", "refused", "a2"),
        ("passport.number", "refused", "a1"),
    ]
    raw = world[ADA].text("reads.jsonl")
    assert "5550" not in raw and "X1234567" not in raw and all({"when", "caller", "field", "purpose", "audience", "result"} <= set(r) for r in lines)


def test_the_tool_reads_the_audience_like_the_brief_does(world, tmp_path):
    # through the tool: the audience comes from a record (a named audience of Ada alone: amber)
    data = tmp_path / "data"
    from acquaint.store import Store

    disk = Store(data)
    disk[ADA] = {name: world.files[f"{ADA}/{name}"] for name in ("PROFILE.md", "facts.yaml")}
    pub = tools.fact("person:ada", "phone.mobile", purpose="call", audience=json.dumps(PUBLIC), data_dir=str(data))
    assert pub["ok"] is False and "amber" in pub["refused"]
    unknown = tools.fact("person:ada", "phone.mobile", purpose="call", data_dir=str(data))  # no audience: public
    assert unknown["ok"] is False
    assert tools.fact("person:ada", "name.full", data_dir=str(data))["value"] == "Ada Lovelace"


def test_check_flags_a_draft_containing_a_red_value_or_an_amber_one_above_the_audience(world, tmp_path):
    data = tmp_path / "data"
    from acquaint.store import Store

    disk = Store(data)
    disk[ADA] = {name: world.files[f"{ADA}/{name}"] for name in ("PROFILE.md", "facts.yaml")}
    red = tools.check("Her passport is X1234567, as you know.", data_dir=str(data))
    assert any(f["field"] == "passport.number" and f["label"] == "red" for f in red["facts_leaked"])
    assert "X1234567" not in json.dumps(red)  # the finding never repeats the value
    amber = tools.check("Call +45 5550 1234 tomorrow.", data_dir=str(data))  # no audience: public
    assert any(f["field"] == "phone.mobile" for f in amber["facts_leaked"])
    clean = tools.check("Ada Lovelace wrote this.", data_dir=str(data))
    assert clean["facts_leaked"] == []
