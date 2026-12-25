"""A renamed record is still the one the ledgers, links and seals name by its bare id; the same word elsewhere is left alone.

Everybody here is invented.
"""

import pytest

from acquaint import tools
from acquaint.asks import new_ask, new_said, read_asks, read_said, write_asks, write_said
from acquaint.disclosure import disclose
from acquaint.edit import new_entity, rename_entity
from acquaint.locks import ledger_lock
from acquaint.records import load_yaml, map_seals
from acquaint.store import Store

TODAY = "2026-09-11"
AT = "2026-09-10T10:00:00+00:00"
REF = "github:example/loom#1"


@pytest.fixture
def people(store):
    """Ada Lovelace, Bram Example and the project Heron."""
    for kind, name in (("person", "Ada Lovelace"), ("person", "Bram Example"), ("project", "Heron")):
        new_entity(store, kind, name, today=TODAY)
    return store


def _seal(store, key, written):
    path = f"{key}/PROFILE.md"
    store.files[path] = store.files[path].replace("---\n", f"---\nsealed_from: {written}\nlabel_source: operator\n", 1)


def _asks(store, key="projects/heron", **row):
    row = {"ask": "send the drawing", "sender": "ada-lovelace", "to": "bram-example", "ref": REF, "at": AT, **row}
    write_asks(store[key], [new_ask([], **row)])


# ------------------------------------------------------------------- the ledgers


def test_the_asks_ledger_follows_whoever_is_renamed(people):
    _asks(people)
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    [row] = read_asks(people["projects/heron"])
    assert (row["from"], row["to"], row["next"]) == ("ada-lovelace", "bram-weaver", "bram-weaver")
    assert "projects/heron/asks.yaml" in result["relinked"]


def test_who_moved_an_ask_follows_too(people):
    _asks(people)
    path = "projects/heron/asks.yaml"
    people.files[path] = people.files[path].replace("  - state: open\n", "  - state: open\n    by: ada-lovelace\n")
    rename_entity(people, "ada-lovelace", "ada-king", today=TODAY)
    [row] = read_asks(people["projects/heron"])
    assert row["from"] == "ada-king" and row["history"][0]["by"] == "ada-king"


def test_the_readers_of_a_statement_follow(people):
    said = new_said([], ref=REF, at=AT, readers=["ada-lovelace", "bram-example"], claims=["the drawing is late"])
    write_said(people["projects/heron"], [said])
    rename_entity(people, "ada-lovelace", "ada-king", today=TODAY)
    [row] = read_said(people["projects/heron"])
    assert row["readers"] == ["ada-king", "bram-example"]


def test_its_own_ledgers_follow_as_well(people):
    _asks(people, "people/ada-lovelace")
    rename_entity(people, "ada-lovelace", "Ada King", today=TODAY)
    assert read_asks(people["people/ada-king"])[0]["from"] == "ada-king"


def test_a_bare_id_is_followed_only_where_it_names_a_record(people):
    _asks(people, ask="heron or not", sender="heron", thread="heron")
    people.files["people/ada-lovelace/rules.yaml"] = "rules:\n- when: {topic: heron}\n  do: {channel: email}\n  source: operator\n"
    people.files["people/ada-lovelace/views.md"] = "- A heron is a bird. [source: operator]\n"
    rename_entity(people, "project:heron", "osprey", today=TODAY)
    [row] = read_asks(people["projects/osprey"])
    assert row["from"] == "osprey" and row["thread"] == "heron"
    assert "topic: heron" in people.files["people/ada-lovelace/rules.yaml"]
    assert people.files["people/ada-lovelace/views.md"] == "- A heron is a bird. [source: operator]\n"


def test_a_link_by_bare_id_follows(people):
    people.files["people/ada-lovelace/links.yaml"] = "links:\n- to: heron\n  relation: contributesTo\n"
    rename_entity(people, "project:heron", "osprey", today=TODAY)
    assert [link["to"] for link in people["people/ada-lovelace"].links] == ["osprey"]


# --------------------------------------------------- two records with one id


def test_a_bare_id_that_names_the_person_stays_with_the_person(people):
    new_entity(people, "person", "Heron", today=TODAY)
    _asks(people, "people/ada-lovelace", sender="heron")
    _seal(people, "people/bram-example", "[heron]")
    rename_entity(people, "project:heron", "osprey", today=TODAY)
    assert read_asks(people["people/ada-lovelace"])[0]["from"] == "heron", "the person of that id"
    assert people["people/bram-example"].meta["sealed_from"] == ["heron"]
    rename_entity(people, "person:heron", "hera", today=TODAY)
    assert read_asks(people["people/ada-lovelace"])[0]["from"] == "hera"


def test_a_new_id_that_would_name_somebody_else_is_written_with_its_kind(people):
    new_entity(people, "person", "Osprey", today=TODAY)
    _asks(people, sender="heron")
    _seal(people, "people/ada-lovelace", "[heron]")
    rename_entity(people, "project:heron", "osprey", today=TODAY)
    assert read_asks(people["projects/osprey"])[0]["from"] == "project:osprey"
    assert people["people/ada-lovelace"].meta["sealed_from"] == ["project:osprey"]


# ------------------------------------------------------------------------- seals


@pytest.mark.parametrize(
    "written, expected",
    [
        ("[bram-example, dee]", ["bram-weaver", "dee"]),
        ("bram-example", "bram-weaver"),
        ("dee, bram-example", "dee, bram-weaver"),
        ("['@bram-example']", ["@bram-weaver"]),
        ("[person:bram-example]", ["person:bram-weaver"]),
        ("[people/bram-example]", ["people/bram-weaver"]),
        ("[Bram-Example]", ["bram-weaver"]),
        ("\n- bram-example  # until the summer\n- dee", ["bram-weaver", "dee"]),
        ("[bram-example-senior]", ["bram-example-senior"]),
    ],
)
def test_a_seal_still_holds_after_a_rename(people, written, expected):
    _seal(people, "projects/heron", written)
    before = people.files["projects/heron/PROFILE.md"]
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert people["projects/heron"].meta["sealed_from"] == expected
    after = people.files["projects/heron/PROFILE.md"]
    assert len(after.splitlines()) == len(before.splitlines()) and ("until the summer" in after) == ("until the summer" in before)
    assert ("projects/heron/PROFILE.md" in result["relinked"]) == ("senior" not in written)


def test_who_a_record_is_sealed_from_is_the_same_before_and_after(people):
    _seal(people, "projects/heron", "[bram-example]")
    seals = lambda who: disclose(people, [who], today=TODAY)["seals"]  # noqa: E731
    assert seals("bram-example") == [{"entity": "project:heron", "from": "bram-example"}]
    rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert seals("bram-weaver") == [{"entity": "project:heron", "from": "bram-weaver"}]
    assert seals("ada-lovelace") == []


def test_a_seal_on_one_line_follows(people):
    path = "projects/heron/notes.md"
    people.files[path] = "- Late again. [label: amber] [sealed-from: dee, Bram-Example] [source: operator]\n- bram-example said so. [source: operator]\n"
    rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert people.files[path] == "- Late again. [label: amber] [sealed-from: dee, bram-weaver] [source: operator]\n- bram-example said so. [source: operator]\n"


@pytest.mark.parametrize("header", ["sealed_from: [bram-example]\nname: [\n", "sealed_from: [bram-example]\nname: Caf\ufffd\n"])
def test_a_seal_in_a_page_that_cannot_be_read_is_named(people, header):
    new_entity(people, "project", "Loom", today=TODAY)
    text = f"---\n{header}---\n\n## Who\n"
    people.files["projects/loom/PROFILE.md"] = text
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert result["not_relinked"] == ["projects/loom/PROFILE.md"] and people.files["projects/loom/PROFILE.md"] == text


def test_the_references_beside_a_broken_header_still_follow(people):
    people.files["projects/heron/notes.md"] = "---\nname: [\n---\n- By person:bram-example [source: operator]\n"
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert "person:bram-weaver" in people.files["projects/heron/notes.md"]
    assert "projects/heron/notes.md" in result["relinked"]


def test_a_ledger_that_does_not_parse_is_named(people):
    people.files["projects/heron/asks.yaml"] = "asks:\n- {from: bram-example\n"
    people.files["people/ada-lovelace/rules.yaml"] = "rules: [\n"
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert result["not_relinked"] == ["projects/heron/asks.yaml"], "the other one does not have the id"


def test_only_the_seals_of_a_text_are_changed():
    text = "---\nname: ada  # ada\nsealed_from:\n- ada\n- >-\n  ada,\n  bram\nother: {sealed_from: ada}\n---\n\nada [sealed-from: ada] [source: ada]\n"
    changed = map_seals(text, lambda ref: "0123" if ref == "ada" else ref)
    header = load_yaml(changed.split("---\n")[1])[0]
    assert header == {"name": "ada", "sealed_from": ["0123", "0123, bram"], "other": {"sealed_from": "ada"}}
    assert "name: ada  # ada\n" in changed and changed.endswith("\n\nada [sealed-from: 0123] [source: ada]\n")
    assert map_seals("no header\n", str.upper) == "no header\n"


# ------------------------------------------------------------------------- locks


def test_a_rename_waits_for_whoever_writes_the_ledger_and_says_what_it_could_not_change(tmp_path, monkeypatch):
    data = str(tmp_path / "data")
    for name in ("Ada Lovelace", "Bram Example"):
        tools.new("person", name, data_dir=data)
    store = Store(data)
    _asks(store, "people/ada-lovelace")
    monkeypatch.setattr("acquaint.edit.RELINK_LOCK_TIMEOUT", 0.05)
    with ledger_lock(store["people/ada-lovelace"], "asks.yaml"):
        result = tools.rename("person:bram-example", "bram-weaver", data_dir=data)
    assert result["not_relinked"] == ["people/ada-lovelace/asks.yaml"] and "people/ada-lovelace/asks.yaml" in result["summary"]
    assert read_asks(store["people/ada-lovelace"])[0]["to"] == "bram-example"
