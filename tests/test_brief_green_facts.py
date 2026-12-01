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


# ---- findings of the independent review

import json  # noqa: E402

from acquaint import tools  # noqa: E402
from acquaint.facts import brief_lines  # noqa: E402
from acquaint.records import join_frontmatter, split_frontmatter  # noqa: E402
from acquaint.store import Store  # noqa: E402
from test_disclosure_schema import BRAM, _tier, _trust  # noqa: E402

CAROL = "people/carol"
ADA_AND_CAROL = {
    "ref": "email:thread-1",
    "scope": "named",
    "complete": True,
    "readers": [{"channel": "email", "native_id": "ada@example.org"}, {"channel": "email", "native_id": "carol@example.org"}],
}


def _world(store, put, *, carol_tier="open", ada_meta=None):
    _fixture(store, put)
    store.files[f"{ADA}/facts.yaml"] = dump_yaml(FACTS)
    put(store, CAROL, meta={"name": "Carol Example"}, files={
        "trust.yaml": _trust(_tier(carol_tier)),
        "identities.yaml": dump_yaml({"identities": [{"platform": "email", "value": "carol@example.org", "source": "operator"}]}),
    })
    if ada_meta:
        meta, body, _ = split_frontmatter(store.files[f"{ADA}/PROFILE.md"])
        meta.update(ada_meta)
        store.files[f"{ADA}/PROFILE.md"] = join_frontmatter(meta, body)
    return store


def _green(brief):
    return any("timezone" in line for line in brief["facts"])


def test_a_reader_at_exactly_green_gets_green_facts(store, put):
    assert _green(compose_brief(_world(store, put, carol_tier="involved"), ADA, today=TODAY, audience=ADA_AND_CAROL))


def test_a_reader_below_green_mixed_in_removes_them(store, put):
    for tier in ("need-to-know", "reviewed"):
        assert not _green(compose_brief(_world(store, put, carol_tier=tier), ADA, today=TODAY, audience=ADA_AND_CAROL)), tier


def test_a_seal_on_the_record_keeps_green_facts_from_the_sealed_reader(store, put):
    s = _world(store, put, ada_meta={"sealed_from": ["carol"], "label_source": "operator"})
    assert not _green(compose_brief(s, ADA, today=TODAY, audience=ADA_AND_CAROL))


def test_a_seal_naming_nobody_keeps_green_facts_back(store, put):
    s = _world(store, put, ada_meta={"sealed_from": ["nobody-at-all"], "label_source": "operator"})
    assert not _green(compose_brief(s, ADA, today=TODAY, audience=ONLY_ADA))


def test_a_record_above_a_readers_clearance_keeps_green_facts_back(store, put):
    s = _world(store, put, carol_tier="involved", ada_meta={"label": "amber", "label_source": "operator"})
    assert not _green(compose_brief(s, ADA, today=TODAY, audience=ADA_AND_CAROL))


def test_copies_count_when_an_audience_record_is_given(tmp_path, put):
    data = str(tmp_path / "d")
    _world(Store(data), put)
    store = Store(data)
    store.files[f"{BRAM}/identities.yaml"] = dump_yaml({"identities": [{"platform": "email", "value": "bram@example.org", "source": "operator"}]})
    brief = tools.brief("ada", audience=json.dumps(ONLY_ADA), cc=["bram@example.org"], data_dir=data)
    assert not _green(brief)


def test_brief_lines_never_shows_amber_or_red_whatever_is_passed(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/facts.yaml"] = dump_yaml(FACTS)
    text = "\n".join(brief_lines(store[ADA], max_chars=1000, today=TODAY, labels=("clear", "green", "amber", "red")))
    assert "5550" not in text and "timezone" in text


def test_a_green_pointer_is_never_a_brief_line(store, put):
    _fixture(store, put)
    data = {"schema": "acquaint/facts/v1", "facts": {"api.token": {"pointer": "secret:ada-token", "label": "green", "source": "operator", "recorded": "2026-11-09"}}}
    store.files[f"{ADA}/facts.yaml"] = dump_yaml(data)
    brief = compose_brief(store, ADA, today=TODAY, audience=ONLY_ADA)
    assert "secret:" not in brief["text"] and not brief["facts"]


def test_clear_facts_come_before_green_ones_when_the_budget_bites(put):
    s = Store(files={})
    row = {"source": "operator", "recorded": "2026-11-09"}
    put(s, "people/ada", meta={"name": "Ada"}, files={"facts.yaml": dump_yaml({"schema": "acquaint/facts/v1", "facts": {
        "name.full": {"value": "Ada Lovelace", "label": "clear", **row},
        "address.city": {"value": "Paris " * 20, "label": "green", **row},
        "titles.current": {"value": "Analyst", "label": "clear", **row},
    }})})
    lines = brief_lines(s["people/ada"], max_chars=120, today="2026-11-10", labels=("clear", "green"))
    assert any("titles.current" in line for line in lines)
