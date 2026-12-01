"""The brief's Facts block adds `green` facts for an audience cleared for them, never for a public or unknown one (#39)."""

from acquaint.brief import compose_brief
from acquaint.records import dump_yaml

from test_brief_ceiling import ONLY_ADA, PUBLIC, _fixture
from test_disclosure_schema import ADA, TODAY

FACTS = {
    "schema": "acquaint/facts/v1",
    "facts": {
        "name.full": {"value": "Ada Lovelace", "label": "clear", "source": "operator", "recorded": "2026-11-09"},
        "timezone": {"value": "Europe/Paris", "label": "green", "source": "operator", "recorded": "2026-11-09"},
        "phone.mobile": {"value": "+45 5550 1234", "label": "amber", "source": "operator", "recorded": "2026-11-09"},
    },
}


def _brief(store, put, **kw):
    _fixture(store, put)
    store.files[f"{ADA}/facts.yaml"] = dump_yaml(FACTS)
    return compose_brief(store, ADA, today=TODAY, **kw)


def test_green_facts_reach_an_audience_cleared_for_them(store, put):
    brief = _brief(store, put, audience=ONLY_ADA)
    assert any("timezone" in line for line in brief["facts"]) and "5550" not in brief["text"]


def test_a_public_or_unknown_audience_gets_clear_facts_only(store, put):
    for kw in ({"audience": PUBLIC}, {}):
        brief = _brief(store, put, **kw)
        assert any("name.full" in line for line in brief["facts"])
        assert not any("timezone" in line for line in brief["facts"]), kw
