"""A fact that is never stored: a pointer to a secret, resolved only on the operator's own surface (#40)."""

import copy

import pytest

from acquaint import tools
from acquaint.facts import brief_lines, fact_value, facts_problems
from acquaint.factread import leaked_facts, read_fact
from acquaint.records import dump_yaml

from test_brief_ceiling import _fixture
from test_disclosure_schema import ADA, TODAY

FACTS = {
    "schema": "acquaint/facts/v1",
    "facts": {
        "name.full": {"value": "Ada Lovelace", "label": "clear", "source": "operator", "recorded": "2026-11-09"},
        "api.token": {"pointer": "secret:ada/api-token", "label": "red", "source": "operator", "recorded": "2026-11-09"},
        "bank.account": {"pointer": "op://vault/bank/account", "label": "amber", "source": "operator", "recorded": "2026-11-09"},
    },
}


@pytest.fixture
def world(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/facts.yaml"] = dump_yaml(FACTS)
    return store


def _problems(data):
    return [r for _, r, _ in facts_problems(dump_yaml(data), today=TODAY)]


def test_a_pointer_fact_lints_clean_and_needs_exactly_one_of_value_and_pointer():
    assert _problems(FACTS) == []
    both = copy.deepcopy(FACTS)
    both["facts"]["api.token"]["value"] = "s3cret"
    assert "facts-shape" in _problems(both)
    neither = copy.deepcopy(FACTS)
    del neither["facts"]["api.token"]["pointer"]
    assert "facts-shape" in _problems(neither)


@pytest.mark.parametrize("bad", ["has a space", "no-scheme", "secret:" + "x" * 300, "secret:a\nb", 5])
def test_a_pointer_is_one_short_reference(bad):
    data = copy.deepcopy(FACTS)
    data["facts"]["api.token"]["pointer"] = bad
    assert "facts-shape" in _problems(data)


def test_a_pointer_fact_is_never_a_brief_line_nor_a_who_value(world):
    entity = world[ADA]
    assert not any("api.token" in line or "secret:" in line for line in brief_lines(entity, max_chars=2000, today=TODAY))
    value, refusal = fact_value(entity, "api.token", today=TODAY)
    assert value is None


def test_fact_returns_the_pointer_not_a_value_and_never_for_an_outgoing_audience(world):
    for field in ("api.token", "bank.account"):
        out = read_fact(world, ADA, field, least_clearance="red", ceiling="the operator", purpose="p", caller="mine", red_callers=("mine",), outgoing=False, today=TODAY)
        assert out["ok"] is False and out["pointer"] and "value" not in out and "operator's own surface" in out["note"]
    public = read_fact(world, ADA, "bank.account", least_clearance="clear", ceiling="world-readable", purpose="p", today=TODAY)
    assert "pointer" not in public  # the reference itself is not handed to a public audience


def test_a_pointer_read_is_logged_for_amber_and_red(world):
    read_fact(world, ADA, "bank.account", least_clearance="amber", ceiling="named", purpose="pay", caller="a1", today=TODAY)
    assert "bank.account" in world[ADA].text("reads.jsonl")




# ---- findings of the independent review


@pytest.mark.parametrize(
    "bad",
    ["ada:hunter2", "https://ada:hunter2@bank.example/acct", "op://vault/item?token=sk_live_abc", "secret:a\x1b[2Jb", "secret:a‮b", "data:text/plain,hunter2", "secret:a:b"],
)
def test_a_pointer_cannot_carry_credentials_or_control_characters(bad):
    data = copy.deepcopy(FACTS)
    data["facts"]["api.token"]["pointer"] = bad
    assert "facts-shape" in _problems(data)


def test_a_never_stored_field_is_not_clear():
    data = copy.deepcopy(FACTS)
    data["facts"]["api.token"]["label"] = "clear"
    assert _problems(data) != []


def test_a_clear_pointer_never_breaks_nor_enters_the_brief(world):
    data = copy.deepcopy(FACTS)
    data["facts"]["api.token"]["label"] = "clear"
    world.files[f"{ADA}/facts.yaml"] = dump_yaml(data)
    assert all("api.token" not in line for line in brief_lines(world[ADA], max_chars=2000, today=TODAY))


def test_the_internal_flag_never_reaches_a_caller(world):
    out = read_fact(world, ADA, "bank.account", least_clearance="amber", ceiling="named", purpose="pay", today=TODAY)
    assert set(out) == {"ok", "pointer", "label", "note"}


def test_a_red_pointer_is_refused_to_an_unlisted_caller_and_for_an_outgoing_text(world):
    kw = dict(least_clearance="red", ceiling="x", purpose="p", today=TODAY)
    assert "pointer" not in read_fact(world, ADA, "api.token", caller="other", red_callers=("mine",), outgoing=False, **kw)
    assert "pointer" not in read_fact(world, ADA, "api.token", caller="mine", red_callers=("mine",), outgoing=True, **kw)


def test_a_pointer_read_logs_the_result_never_the_reference(world):
    import json

    read_fact(world, ADA, "bank.account", least_clearance="amber", ceiling="named", purpose="pay", caller="a1", today=TODAY)
    row = json.loads(world[ADA].text("reads.jsonl").splitlines()[-1])
    assert row["result"] == "pointer" and "op://" not in json.dumps(row)


def test_the_fact_summary_says_a_pointer_was_handed_over(world, monkeypatch):
    monkeypatch.setattr(tools, "_store", lambda _: world)
    out = tools.fact(ADA, "bank.account", purpose="pay", confirmed_by_operator=True)
    assert out["pointer"] and "not available" not in out["summary"]


def test_an_explicit_null_pointer_does_not_hide_a_clear_value(world):
    data = copy.deepcopy(FACTS)
    data["facts"]["name.full"]["pointer"] = None
    world.files[f"{ADA}/facts.yaml"] = dump_yaml(data)
    assert any("name.full" in line for line in brief_lines(world[ADA], max_chars=2000, today=TODAY))


def test_the_gate_flags_a_pasted_reference_of_a_guarded_pointer(world):
    found = leaked_facts(world, "the token is secret:ada/api-token", today=TODAY)
    assert [(f["field"], f.get("kind")) for f in found] == [("api.token", "pointer")]
    assert "secret:ada" not in str(found)
