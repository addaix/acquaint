"""Findings of the independent review of `fact` (#40), as tests."""

import copy
import inspect
import json

import pytest

from acquaint import tools
from acquaint.brief import audience_clearance
from acquaint.factread import leaked_facts, read_fact
from acquaint.records import dump_yaml, join_frontmatter, split_frontmatter
from test_disclosure_schema import ADA, BRAM, TODAY
from test_fact_read import FACTS, _read, world  # noqa: F401


def test_a_seal_beats_the_clearance(world):
    world.files[f"{BRAM}/trust.yaml"] = world.files[f"{ADA}/trust.yaml"]
    meta, body, _ = split_frontmatter(world.files[f"{ADA}/PROFILE.md"])
    meta["sealed_from"] = ["bram"]
    world.files[f"{ADA}/PROFILE.md"] = join_frontmatter(meta, body)
    to_bram = {"ref": "email:bram@example.org", "scope": "named", "complete": True, "readers": ["person:bram"]}
    least, words, _, sealed = audience_clearance(world, world[ADA], audience=to_bram, today=TODAY)
    assert sealed
    for field, kw in (("phone.mobile", {"purpose": "p"}), ("name.full", {})):
        assert not read_fact(world, ADA, field, least_clearance=least, ceiling=words, sealed=sealed, today=TODAY, **kw)["ok"]


def test_mcp_cannot_claim_the_operators_word():
    from acquaint.mcp import _without

    params = inspect.signature(_without(tools.fact)).parameters
    assert "confirmed_by_operator" not in params and "caller" not in params


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.__setitem__("notes", "x"),
        lambda d: d["facts"].__setitem__("Passport.number", dict(d["facts"]["passport.number"])),
        lambda d: d["facts"]["passport.number"].__setitem__("valid_to", "2025-01-01"),
        lambda d: d["facts"]["passport.number"].pop("source"),
        lambda d: d["facts"]["passport.number"].__setitem__("status", "proposed"),
    ],
)
def test_the_gate_sees_red_values_the_reader_cannot(world, mutate):
    data = copy.deepcopy(FACTS)
    mutate(data)
    world.files[f"{ADA}/facts.yaml"] = dump_yaml(data)
    assert leaked_facts(world, "Her passport is X1234567.", today=TODAY)


@pytest.mark.parametrize(
    "draft",
    ["Call +4555501234.", "Call +45-5550-1234.", "Call (+45) 5550 1234.", "Call +45 5550​1234.", "ref_X1234567_x"],
)
def test_the_gate_sees_reformatted_values(world, draft):
    assert leaked_facts(world, draft, today=TODAY)


def test_a_common_word_that_is_a_green_value_does_not_fail_check(world):
    assert leaked_facts(world, "We need an analyst for this.", today=TODAY) == []


def test_an_audience_cleared_for_amber_is_not_flagged_for_amber(world):
    assert leaked_facts(world, "Call +45 5550 1234.", least_clearance="amber", today=TODAY) == []


def test_amber_always_needs_a_purpose_and_the_confirmation_is_logged(world):
    assert not _read(world, "phone.mobile", least_clearance="clear", confirmed_by_operator=True)["ok"]
    assert _read(world, "phone.mobile", least_clearance="clear", purpose="p", confirmed_by_operator=True)["ok"]
    row = json.loads(world[ADA].text("reads.jsonl").splitlines()[-1])
    assert row["confirmed_by_operator"] is True and row["clearance"] == "clear"


def test_confirmation_is_monotone(world):
    kw = dict(least_clearance="clear", purpose="p", confirmed_by_operator=True)
    assert _read(world, "titles.current", **kw)["ok"] == _read(world, "phone.mobile", **kw)["ok"] is True


def test_one_read_is_one_line_and_is_capped(world):
    _read(world, "phone.mobile", least_clearance="amber", purpose='x {"result": "ok"}' + "y" * 5000, caller="a1")
    raw = world[ADA].text("reads.jsonl")
    assert len(raw.splitlines()) == 1 and len(raw) < 2000


def test_probing_a_non_current_red_field_is_logged(world):
    data = copy.deepcopy(FACTS)
    data["facts"]["passport.number"]["status"] = "proposed"
    world.files[f"{ADA}/facts.yaml"] = dump_yaml(data)
    _read(world, "passport.number", least_clearance="clear", caller="probe")
    assert world[ADA].text("reads.jsonl")


def test_amber_is_refused_to_an_audience_cleared_only_for_green(world):
    assert not _read(world, "phone.mobile", least_clearance="green", ceiling="involved", purpose="call her")["ok"]


def test_red_is_refused_to_an_unlisted_caller_even_when_not_outgoing(world):
    assert not _read(world, "passport.number", least_clearance="red", ceiling="op", caller="other", red_callers=("mine",), outgoing=False)["ok"]


def test_red_is_refused_by_default_outgoing(world):
    assert not _read(world, "passport.number", least_clearance="red", ceiling="x", caller="mine", red_callers=("mine",))["ok"]


def test_the_gate_flags_red_even_for_a_red_cleared_reader_and_ignores_case(world):
    assert leaked_facts(world, "passport x1234567", least_clearance="red", today=TODAY)
