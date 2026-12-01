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
  address.home: {value: "12 St James Square", label: red, source: "https://example.org/ada", recorded: 2026-11-09}
  phones.mobile: {value: "+44 7000 000000", label: amber, source: "https://example.org/ada", recorded: 2026-11-09}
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
    assert "St James" not in text and "+44" not in text  # red and amber never shown
    assert "Writing card" not in text and "How to reach them" not in text  # a card, not a brief


def test_the_facts_give_way_to_the_cap_and_say_how_many(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        files={"facts.yaml": _many_facts(40)})  # fmt: skip
    out = _card(store)
    assert len(out["text"]) <= 1000
    assert out["facts"][0] == "- name.full: Ada Lovelace"  # the name survives the cut
    assert "more: `acquaint who ada-lovelace -f <name>`" in out["facts"][-1]
    assert not any("over this purpose" in w for w in out["warnings"])


def test_a_lint_failure_is_never_cut_and_an_overrun_says_so(store, put):
    # a fact without a source is a lint error: the brief must keep saying the record is broken
    broken = _many_facts(40) + '  bad.one: {value: "v", label: clear, recorded: 2026-11-09}\n'
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True},
        files={"facts.yaml": broken})  # fmt: skip
    out = _card(store)
    assert "lint error" in out["text"]
    assert len(out["text"]) <= 1000 or any("over this purpose" in w for w in out["warnings"])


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
