"""Follow-ups of the pack review (#85): the draft's own Cc/Bcc reach the audience, a caller-built audience record is checked, and the pack records the audience it was built for."""

import sys
import types

import pytest

from acquaint import tools
from acquaint.brief import compose_brief
from acquaint.pack import audience_fingerprint, compose_pack
from acquaint.store import AcquaintError

from test_brief_ceiling import ONLY_ADA, PUBLIC, _fixture
from test_disclosure_schema import ADA, TODAY

THREAD = "slack:example-org/1700000000.000100"


def _empty_reader(ref, *, since=None, limit=None):
    return {"ref": ref, "messages": [], "parent": None}


def test_the_drafts_copies_are_handed_to_the_audience_reader(store, put):
    _fixture(store, put)
    seen = []

    def reader(ref, draft=None):
        seen.append(draft)
        return ONLY_ADA

    compose_brief(store, ADA, ref="email:ada@example.org", audience_reader=reader, draft={"bcc": ["dee@example.org"]}, today=TODAY)
    assert seen and list(seen[0].bcc) == ["dee@example.org"] if hasattr(seen[0], "bcc") else seen[0]["bcc"] == ["dee@example.org"]


def test_a_reader_that_takes_only_the_ref_still_works_without_a_draft(store, put):
    _fixture(store, put)
    brief = compose_brief(store, ADA, ref="email:ada@example.org", audience_reader=lambda ref: ONLY_ADA, today=TODAY)
    assert brief["register_context"]["reader_keys"]


def test_the_default_reader_asks_correspond_with_the_draft(store, put, monkeypatch):
    _fixture(store, put)
    calls = []

    class Draft:
        def __init__(self, **fields):
            self.fields = fields

    fake = types.SimpleNamespace(
        Draft=Draft,
        audience=lambda ref, draft=None: calls.append((ref, draft)) or ONLY_ADA,
    )
    monkeypatch.setitem(sys.modules, "correspond", fake)
    compose_brief(store, ADA, ref="email:ada@example.org", draft={"cc": ["x@example.org"], "bcc": ["y@example.org"]}, today=TODAY)
    ref, draft = calls[0]
    assert ref == "email:ada@example.org" and draft.fields["cc"] == ["x@example.org"] and draft.fields["bcc"] == ["y@example.org"]


def test_the_tools_take_the_copies_as_flat_arguments(tmp_path):
    import inspect

    for tool in (tools.brief, tools.pack):
        params = inspect.signature(tool).parameters
        assert {"cc", "bcc"} <= set(params), tool.__name__


@pytest.mark.parametrize(
    "record",
    [
        {"ref": "x", "scope": "named", "complete": True, "readers": []},  # complete, yet nobody listed
        {"ref": "x", "scope": "named", "complete": "yes", "readers": [{"channel": "email", "native_id": "a@example.org"}]},
        {"ref": "x", "scope": "public", "complete": True, "readers": []},  # a public audience is never complete
        {"ref": "x", "scope": "named", "complete": True, "readers": "ada"},
    ],
)
def test_a_caller_built_audience_that_claims_completeness_without_the_readers_is_refused(store, put, record):
    _fixture(store, put)
    with pytest.raises(AcquaintError, match="audience"):
        compose_brief(store, ADA, audience=record, today=TODAY)


def test_a_well_formed_complete_audience_is_still_accepted(store, put):
    _fixture(store, put)
    assert compose_brief(store, ADA, audience=ONLY_ADA, today=TODAY)["register_context"]["complete"]


def test_the_pack_records_the_audience_it_was_built_for(store, put):
    _fixture(store, put)
    pack = compose_pack(store, ADA, ref=ONLY_ADA["ref"], conversation_reader=_empty_reader, audience_reader=lambda ref: ONLY_ADA, today=TODAY)
    again = compose_pack(store, ADA, ref=ONLY_ADA["ref"], conversation_reader=_empty_reader, audience_reader=lambda ref: ONLY_ADA, today=TODAY)
    wider = {**ONLY_ADA, "readers": [*ONLY_ADA["readers"], {"channel": "email", "native_id": "dee@example.org"}]}
    other = compose_pack(store, ADA, ref=ONLY_ADA["ref"], conversation_reader=_empty_reader, audience_reader=lambda ref: wider, today=TODAY)
    assert pack["audience"]["hash"] == again["audience"]["hash"] != other["audience"]["hash"]
    assert pack["audience"]["hash"] in pack["text"] and "audience" in pack["text"].split("### Send-time check")[1]
    public = compose_pack(store, ADA, ref="github:example/app#12", conversation_reader=_empty_reader, audience_reader=lambda ref: PUBLIC, today=TODAY)
    assert public["audience"]["hash"] != pack["audience"]["hash"] and public["audience"]["complete"] is False


def test_the_fingerprint_does_not_depend_on_the_order_of_the_readers():
    one = {"scope": "named", "complete": True, "readers": [{"channel": "email", "native_id": "a@example.org"}, {"channel": "email", "native_id": "b@example.org"}]}
    two = {**one, "readers": list(reversed(one["readers"]))}
    assert audience_fingerprint(one) == audience_fingerprint(two)
