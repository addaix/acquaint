"""The operator marker anchored outside the shared store, and `operator_key` on `Store` (#63)."""

import pytest

from acquaint import tools
from acquaint.lint import lint_store
from acquaint.lookup import find_entity
from acquaint.store import AcquaintError, Store


def _people(root, **marked):
    store = Store(root, **marked)
    for slug, extra in (("ada-lovelace", {"operator": True}), ("grace-example", {})):
        store[f"people/{slug}"] = {"PROFILE.md": f"---\nid: {slug}\nname: {slug}\n" + "".join(f"{k}: {str(v).lower()}\n" for k, v in extra.items()) + "---\n"}
    return store


def test_operator_key_is_the_marked_person(tmp_path):
    store = _people(tmp_path / "data")
    assert store.operator_key() == "people/ada-lovelace"


def test_a_self_anchored_outside_the_store_wins_over_a_marker_that_moved(tmp_path):
    store = _people(tmp_path / "data", self_id="people/grace-example")
    assert store.operator_key() == "people/grace-example"
    assert find_entity(store, "self") == "people/grace-example"  # the marker on Ada (moved there by a commit) does not decide
    errors = [f for f in lint_store(store)["errors"] if f["rule"] == "operator-marker"]
    assert errors and "people/ada-lovelace" in errors[0]["message"] and "anchored" in errors[0]["message"]


def test_the_anchor_may_be_given_as_an_id_and_must_name_a_person(tmp_path):
    assert _people(tmp_path / "a", self_id="grace-example").operator_key() == "people/grace-example"
    with pytest.raises(AcquaintError, match="names no person"):
        _people(tmp_path / "b", self_id="nobody").operator_key()


def test_the_marker_on_the_anchored_person_is_fine(tmp_path):
    store = _people(tmp_path / "data", self_id="people/ada-lovelace")
    assert not [f for f in lint_store(store)["errors"] if f["rule"] == "operator-marker"]


def test_the_config_file_is_the_anchor_of_the_default_store(tmp_path, monkeypatch):
    config = tmp_path / "config" / "acquaint"
    config.mkdir(parents=True)
    (config / "config.toml").write_text('self = "grace-example"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))  # where Windows looks
    data = tmp_path / "data"
    _people(data)  # written without the config
    monkeypatch.setenv("ACQUAINT_DATA_DIR", str(data))
    assert Store().operator_key() == "people/grace-example"  # the default store reads the config
    assert Store(data).operator_key() == "people/ada-lovelace"  # an explicit data dir does not (tests, other stores)


def test_lint_of_one_record_also_flags_a_second_marker(tmp_path):
    store = _people(tmp_path / "data")
    store["people/bob-example"] = {"PROFILE.md": "---\nid: bob-example\nname: Bob\noperator: true\n---\n"}
    one = lint_store(store, "people/bob-example")
    assert any(f["rule"] == "operator-marker" for f in one["errors"])


def test_forget_and_the_tools_name_the_operator_through_the_store(tmp_path):
    store = _people(tmp_path / "data")
    out = tools.who("self", data_dir=str(tmp_path / "data"))
    assert out["id"] == "ada-lovelace" and store.operator_key() == "people/ada-lovelace"
