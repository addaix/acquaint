"""The operator's card and the marker that names it (issue #39): ``brief self --purpose intro``
under 1,000 characters with no amber or red value, and lint asking for the marker where a store
keeps typed facts."""

import pytest

from acquaint.brief import compose_brief
from acquaint.lint import lint_store

FACTS = """schema: acquaint/facts/v1
facts:
  name.full: {value: "Ada Lovelace", label: clear, source: "https://example.org/ada", recorded: 2026-11-09}
  speakToAs.pronouns: {value: "she/her", label: clear, source: "https://example.org/ada", recorded: 2026-11-09}
  titles.current: {value: "Analyst of the Analytical Engine", label: clear, source: "https://example.org/ada", recorded: 2026-11-09}
  timeZone: {value: "Europe/London", label: clear, source: "https://example.org/ada", recorded: 2026-11-09}
  address.home: {value: "1 Example Row", label: red, source: "https://example.org/ada", recorded: 2026-11-09}
  phones.mobile: {value: "07700 900123", label: amber, source: "https://example.org/ada", recorded: 2026-11-09}
"""


def _many_facts(n: int) -> str:
    rows = "".join(
        f'  notes.n{i:02d}: {{value: "{"x" * 60} {i}", label: clear, source: "https://example.org/ada", recorded: 2026-11-09}}\n'
        for i in range(n)
    )
    return FACTS + rows


def _card(store, **kw):
    return compose_brief(store, "people/ada-lovelace", purpose="intro", today="2026-12-01", **kw)


def test_the_operator_card_is_short_and_holds_no_amber_or_red(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        body="## Who\nA mathematician.\n", files={"facts.yaml": FACTS})  # fmt: skip
    text = _card(store)["text"]
    assert len(text) < 1000
    assert "name.full: Ada Lovelace" in text and "titles.current: Analyst" in text
    assert "Example Row" not in text and "07700" not in text  # red and amber never shown
    assert "Writing card" not in text and "How to reach them" not in text  # a card, not a brief


def test_the_facts_give_way_to_the_cap_and_say_how_many(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        files={"facts.yaml": _many_facts(40)})  # fmt: skip
    out = _card(store)
    assert len(out["text"]) <= 1000
    assert out["facts"][0] == "- name.full: Ada Lovelace"  # the name survives the cut
    assert "more: `acquaint who ada-lovelace -f <name>`" in out["facts"][-1]
    assert not any("over this purpose" in w for w in out["warnings"])


def test_a_lint_failure_is_never_cut(store, put):
    broken = _many_facts(40) + '  bad.one: {value: "v", label: clear, recorded: 2026-11-09}\n'
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        files={"facts.yaml": broken})  # fmt: skip
    out = _card(store)
    assert "lint error" in out["text"] and len(out["text"]) <= 1000


def test_a_floor_over_the_cap_keeps_the_name_and_says_why(store, put):
    # a title too long to fit: the card keeps its name line and the count, and warns
    long_name = "Ada " + "Lovelace " * 130
    put(store, "people/ada-lovelace", meta={"name": long_name, "operator": True},
        files={"facts.yaml": _many_facts(10)})  # fmt: skip
    out = _card(store)
    assert out["facts"][0].startswith("- name.full:")
    assert out["facts"][1].startswith("- (+")
    assert any("never cut" in w and "over this purpose" in w for w in out["warnings"])


@pytest.mark.parametrize("cap", [400, 300, 230])
def test_the_note_never_stands_without_the_name(store, put, cap):
    from acquaint.brief import _hold_to
    from acquaint.facts import brief_lines

    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        files={"facts.yaml": _many_facts(40)})  # fmt: skip
    entity = store["people/ada-lovelace"]
    out = _card(store)
    out["facts"] = brief_lines(entity, max_chars=1000, today="2026-12-01", labels=("clear",))
    _hold_to(entity, out, cap, today="2026-12-01", facts_budget=1000, labels=("clear",))
    assert out["facts"][0].startswith("- name.full:")
    assert len(out["text"]) <= cap or any("over this purpose" in w for w in out["warnings"])


def test_the_description_stays_off_the_card(store, put):
    put(store, "people/ada-lovelace",
        meta={"name": "Ada Lovelace", "operator": True, "description": "Free text that is no labelled fact."},
        files={"facts.yaml": FACTS})  # fmt: skip
    assert "Free text" not in _card(store)["text"]
    other = compose_brief(store, "people/ada-lovelace", purpose="inform", today="2026-12-01")["text"]
    assert "Free text" in other  # other briefs as before


def test_a_cleared_audience_sees_green_never_amber_or_red(store, put):
    green = FACTS + '  location.city: {value: "Exampleton", label: green, source: "https://example.org/ada", recorded: 2026-11-09}\n'
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        files={"facts.yaml": green})  # fmt: skip
    public = _card(store, audience={"scope": "public"})["text"]
    assert "Exampleton" not in public and "Example Row" not in public and "07700" not in public


def test_other_purposes_are_not_capped(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, files={"facts.yaml": _many_facts(40)})
    text = compose_brief(store, "people/ada-lovelace", purpose="inform", today="2026-12-01")["text"]
    assert len(text) > 1000  # the brief as before: its own facts budget, its other sections


def _marker_warnings(store):
    found = lint_store(store, today="2026-12-01")
    return [f for f in found["warnings"] if f["rule"] == "operator-marker"]


def test_lint_asks_for_the_marker_only_where_the_store_keeps_typed_facts(store, put):
    put(store, "people/grace-example", meta={"name": "Grace Example"})
    assert _marker_warnings(store) == []  # no facts anywhere: nothing to ask
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, files={"facts.yaml": FACTS})
    (warning,) = _marker_warnings(store)
    assert "operator: true" in warning["message"]
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True}, files={"facts.yaml": FACTS})
    assert _marker_warnings(store) == []


@pytest.mark.parametrize("severity", ["errors", "warnings"])
def test_a_second_marker_is_still_an_error_not_a_warning(store, put, severity):
    put(store, "people/ada-lovelace", meta={"name": "Ada", "operator": True}, files={"facts.yaml": FACTS})
    put(store, "people/grace-example", meta={"name": "Grace", "operator": True})
    found = lint_store(store, today="2026-12-01")[severity]
    rules = [f for f in found if f["rule"] == "operator-marker"]
    assert (len(rules) == 1) if severity == "errors" else (rules == [])


def test_no_marker_warning_beside_a_person_whose_frontmatter_does_not_parse(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, files={"facts.yaml": FACTS})
    store["people/grace-example"] = {"PROFILE.md": "---\nname: [unclosed\n---\n"}
    assert _marker_warnings(store) == []  # Grace may be the operator: her record is reported on its own
