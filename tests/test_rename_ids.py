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
from acquaint.store import AcquaintError, Store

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


def _loom(store, sealed_from, **links):
    """The project Loom, sealed from ``sealed_from``, and people linked to records: who it is not cleared for, before and after."""
    new_entity(store, "project", "Loom", today=TODAY)
    store.files["projects/loom/PROFILE.md"] = f"---\nname: Loom\nlabel: clear\nlabel_source: operator\nsealed_from: {sealed_from}\n---\n\n## Who\nx\n"
    for person, to in links.items():
        store.files[f"people/{person}/links.yaml"] = f"links:\n- {{to: '{to}', relation: member, source: operator}}\n"


def _kept_from(store, who):
    return disclose(store, [who], today=TODAY)["entities"]["project:loom"].get("not_cleared")


def test_a_person_renamed_to_the_id_of_a_project_does_not_take_its_seals_and_asks(people):
    new_entity(people, "person", "Dee", today=TODAY)
    _loom(people, "[heron]", dee="project:heron")
    _asks(people, sender="heron")
    people.files["projects/loom/notes.md"] = "- Late. [sealed-from: heron] [source: operator]\n"
    assert _kept_from(people, "dee") == ["dee"]
    result = rename_entity(people, "bram-example", "heron", today=TODAY)
    assert _kept_from(people, "dee") == ["dee"], "it is still sealed from the project's people"
    assert people["projects/loom"].meta["sealed_from"] == ["project:heron"]
    assert "[sealed-from: project:heron]" in people.files["projects/loom/notes.md"]
    assert read_asks(people["projects/heron"])[0]["from"] == "project:heron"
    assert result["not_relinked"] == []


@pytest.mark.parametrize("renamed, to", [("project:acme", "zeta"), ("org:acme", "zeta"), ("person:bram-example", "acme")])
def test_a_seal_that_could_be_one_of_two_records_names_both(people, renamed, to):
    for kind, name in (("project", "Acme"), ("org", "Acme"), ("person", "Dee")):
        new_entity(people, kind, name, today=TODAY)
    _loom(people, "[acme]", **{"ada-lovelace": "project:acme", "dee": "org:acme"})
    assert (_kept_from(people, "dee"), _kept_from(people, "ada-lovelace")) == (["dee"], ["ada-lovelace"])
    result = rename_entity(people, renamed, to, today=TODAY)
    assert (_kept_from(people, "dee"), _kept_from(people, "ada-lovelace")) == (["dee"], ["ada-lovelace"])
    assert result["not_relinked"] == ["projects/loom/PROFILE.md"], "it no longer keeps out everybody"


def test_an_id_that_could_be_one_of_two_other_records_stays_as_it_is(people):
    for kind in ("project", "org"):
        new_entity(people, kind, "Acme", today=TODAY)
    _loom(people, "[acme, heron]", **{"ada-lovelace": "acme"})
    result = rename_entity(people, "project:heron", "osprey", today=TODAY)
    assert people["projects/loom"].meta["sealed_from"] == ["acme", "osprey"]
    # a third one with that id changes nothing: it is still one of several
    new_entity(people, "group", "Weavers", today=TODAY)
    result = rename_entity(people, "group:weavers", "acme", today=TODAY)
    assert people["projects/loom"].meta["sealed_from"] == ["acme", "osprey"] and result["not_relinked"] == []
    assert people["people/ada-lovelace"].links[0]["to"] == "acme" and result["not_relinked"] == []


@pytest.mark.parametrize("seal", ["osprey", "person:osprey", "people/osprey"])
def test_a_seal_on_an_id_that_nobody_had_is_named_when_somebody_gets_it(people, seal):
    _loom(people, f"[{seal}]")
    people.files["projects/heron/notes.md"] = f"- Late. [sealed-from: {seal}] [source: operator]\n"
    result = rename_entity(people, "bram-example", "osprey", today=TODAY)
    assert sorted(result["not_relinked"]) == ["projects/heron/notes.md", "projects/loom/PROFILE.md"]
    assert people["projects/loom"].meta["sealed_from"] == [seal]


@pytest.mark.parametrize("word", ["timer", "me"])
def test_a_word_that_a_ledger_reads_as_no_record_is_an_id_in_a_seal_and_a_link(people, word):
    new_entity(people, "project", word.title(), today=TODAY)
    new_entity(people, "person", "Dee", today=TODAY)
    _loom(people, f"[{word}]", dee=word)
    _asks(people, sender=word)
    assert _kept_from(people, "dee") == ["dee"]
    rename_entity(people, "bram-example", word, today=TODAY)
    assert people["projects/loom"].meta["sealed_from"] == [f"project:{word}"], "not the person"
    rename_entity(people, f"project:{word}", "clock", today=TODAY)
    assert people["projects/loom"].meta["sealed_from"] in (["project:clock"], ["clock"])
    assert _kept_from(people, "dee") == ["dee"]
    assert read_asks(people["projects/heron"])[0]["from"] == word, "still the operator, or a clock"


def test_a_ledger_does_not_read_a_new_id_as_the_operator(people):
    _asks(people, sender="bram-example")
    result = rename_entity(people, "bram-example", "me", today=TODAY)
    assert read_asks(people["projects/heron"])[0]["from"] == "person:me" and result["not_relinked"] == []


@pytest.mark.parametrize("header", ["lead: {{name}}\n", "age: !!int x\n", "key: !vault abc\n", "? [a, b]\n: 1\n"])
def test_a_rename_goes_on_past_a_page_that_cannot_be_read(people, header):
    new_entity(people, "project", "Loom", today=TODAY)
    text = f"---\nsealed_from: [dee]\n{header}---\n\n## Who\n"
    people.files["projects/loom/PROFILE.md"] = text
    people.files["people/ada-lovelace/links.yaml"] = "links:\n- {to: bram-example, relation: knows}\n"
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert people.files["projects/loom/PROFILE.md"] == text and result["not_relinked"] == []
    assert people["people/ada-lovelace"].links[0]["to"] == "bram-weaver"


def test_a_line_sealed_from_a_project_is_kept_from_the_people_linked_to_it(people):
    from acquaint.brief import compose_brief

    for kind, name in (("project", "Acme"), ("org", "Acme"), ("person", "Dee")):
        new_entity(people, kind, name, today=TODAY)
    for person, to in (("ada-lovelace", "project:acme"), ("dee", "org:acme")):
        people.files[f"people/{person}/links.yaml"] = f"links:\n- {{to: '{to}', relation: member, source: operator}}\n"
        people.files[f"people/{person}/identities.yaml"] = f"identities:\n- {{platform: email, value: {person}@example.org, source: operator, status: active}}\n"
        people.files[f"people/{person}/views.md"] = "- Zanzibar line. [sealed-from: acme] [source: operator]\n- Plain line. [source: operator]\n"

    def shown(person):
        reader = {"channel": "email", "native_id": f"{person}@example.org"}
        audience = {"ref": "email:t", "scope": "named", "complete": True, "readers": [reader]}
        text = compose_brief(people, f"people/{person}", today=TODAY, audience=audience)["text"]
        return "Zanzibar" in text, "Plain line" in text

    assert [shown(p) for p in ("ada-lovelace", "dee")] == [(False, True)] * 2
    known = people.files["people/dee/links.yaml"]
    people.files["people/dee/links.yaml"] = "links:\n- {to: nobody-here, relation: member}\n"
    people.files["people/dee/views.md"] = people.files["people/dee/views.md"].replace("sealed-from: acme", "sealed-from: project:acme")
    assert shown("dee") == (False, True), "a link that cannot be followed may be one to it"
    people.files["people/dee/links.yaml"] = known
    assert shown("dee") == (True, True), "she is linked to the other one"
    people.files["people/dee/views.md"] = people.files["people/dee/views.md"].replace("sealed-from: project:acme", "sealed-from: acme")
    result = rename_entity(people, "project:acme", "zeta", today=TODAY)
    assert "[sealed-from: org:acme, project:zeta]" in people.files["people/dee/views.md"]
    assert [shown(p) for p in ("ada-lovelace", "dee")] == [(False, True)] * 2
    assert result["not_relinked"] == ["people/ada-lovelace/views.md", "people/dee/views.md"]


def test_a_link_that_could_go_to_one_of_two_records_is_left_to_the_operator(people):
    new_entity(people, "person", "Heron", today=TODAY)
    _loom(people, "[project:heron]", **{"ada-lovelace": "heron"})
    assert _kept_from(people, "ada-lovelace") == ["ada-lovelace"], "she may be linked to the project"
    result = rename_entity(people, "project:heron", "osprey", today=TODAY)
    assert _kept_from(people, "ada-lovelace") == ["ada-lovelace"]
    assert result["not_relinked"] == ["people/ada-lovelace/links.yaml"]
    [link] = people["people/ada-lovelace"].links
    assert link["to"] == "heron (person:heron or project:osprey)"
    # and it goes on naming them, whatever they are called next
    result = rename_entity(people, "person:heron", "hera", today=TODAY)
    assert people["people/ada-lovelace"].links[0]["to"] == "heron (person:hera or project:osprey)"
    assert result["not_relinked"] == ["people/ada-lovelace/links.yaml"]


def test_an_ask_that_could_be_of_one_of_two_records_is_left_to_the_operator(people):
    for kind in ("project", "org"):
        new_entity(people, kind, "Acme", today=TODAY)
    _asks(people, sender="acme")
    result = rename_entity(people, "project:acme", "zeta", today=TODAY)
    assert result["not_relinked"] == ["projects/heron/asks.yaml"]
    assert read_asks(people["projects/heron"])[0]["from"] == "acme"


def test_the_operator_is_not_a_person_whose_id_is_me(people):
    new_entity(people, "person", "Me", today=TODAY)
    _asks(people, sender="me")
    rename_entity(people, "person:me", "mel", today=TODAY)
    assert read_asks(people["projects/heron"])[0]["from"] == "me"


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
        ("['bram-example, dee']", ["bram-weaver, dee"]),
        ("[Heron, bram-example]", ["Heron", "bram-weaver"]),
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


@pytest.mark.parametrize(
    "header",
    [
        "sealed_from: [&b bram-example]\nlead: *b\n",
        "lead: &b bram-example\nsealed_from: [*b]\n",
        "base: &b {sealed_from: [bram-example]}\n<<: *b\n",
        "sealed_from: !!set {bram-example: null}\n",
        "sealed_from: ['dee (bram-example said so)']\n",
    ],
    ids=["an anchor", "an alias", "a merge", "a set", "a remark"],
)
def test_a_seal_written_in_a_way_that_is_not_rewritten_is_named_and_kept(people, header):
    new_entity(people, "project", "Loom", today=TODAY)
    text = f"---\nname: Loom\n{header}---\n\n## Who\n"
    people.files["projects/loom/PROFILE.md"] = text
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert result["not_relinked"] == ["projects/loom/PROFILE.md"] and people.files["projects/loom/PROFILE.md"] == text


def test_a_broken_header_that_opens_with_spaces_is_named(people):
    text = "---  \nsealed_from: [bram-example]\nname: [\n---\n"
    people.files["projects/heron/notes.md"] = text
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert result["not_relinked"] == ["projects/heron/notes.md"]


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


def test_an_id_is_left_as_it_was_typed_when_it_still_names_the_same_record(people):
    new_entity(people, "person", "Osprey", today=TODAY)
    _seal(people, "people/ada-lovelace", "[Osprey]")
    result = rename_entity(people, "project:heron", "osprey", today=TODAY)
    assert people["people/ada-lovelace"].meta["sealed_from"] == ["Osprey"] and result["not_relinked"] == []


def test_the_files_are_named_in_one_order_whatever_order_a_disk_lists_them_in():
    class Backwards(dict):
        def __iter__(self):
            return iter(sorted(super().__iter__(), reverse=True))

    store = Store(files=Backwards())
    for name in ("Bram Example", "Zoe Example", "Cy Example", "Mel Example"):
        new_entity(store, "person", name, today=TODAY)
    linked = [f"people/{who}-example/links.yaml" for who in ("cy", "mel", "zoe")]
    for path in linked:
        store.files[path] = "links:\n- {to: bram-example, relation: knows}\n"
    assert rename_entity(store, "bram-example", "bram-weaver", today=TODAY)["relinked"] == linked


def test_a_file_is_named_once(people, monkeypatch):
    from acquaint import edit

    for kind in ("project", "org"):
        new_entity(people, kind, "Acme", today=TODAY)
    write_asks(people["projects/heron"], [new_ask([], ask="x", sender="acme", to="project:acme", ref=REF, at=AT)])

    def gone(entity, file, text):
        raise AcquaintError(file)

    monkeypatch.setattr(edit, "write_whole", gone)
    assert rename_entity(people, "project:acme", "zeta", today=TODAY)["not_relinked"] == ["projects/heron/asks.yaml"]


def test_only_the_files_with_such_an_id_are_named(people):
    for kind in ("project", "org"):
        new_entity(people, kind, "Acme", today=TODAY)
    _asks(people, "people/ada-lovelace", sender="acme")
    _asks(people, "projects/heron", sender="bram-example")
    assert rename_entity(people, "project:acme", "zeta", today=TODAY)["not_relinked"] == ["people/ada-lovelace/asks.yaml"]


@pytest.mark.parametrize("error, named", [(KeyError, []), (AcquaintError, ["projects/heron/asks.yaml"])])
def test_a_rename_goes_on_past_a_file_that_went_away(people, monkeypatch, error, named):
    from acquaint import edit

    _asks(people)
    people.files["projects/heron/links.yaml"] = "links:\n- {to: bram-example, relation: knows}\n"

    def gone(entity, file, text):
        raise error(file)

    monkeypatch.setattr(edit, "write_whole", gone)
    result = rename_entity(people, "bram-example", "bram-weaver", today=TODAY)
    assert result["not_relinked"] == named
    assert people["projects/heron"].links[0]["to"] == "bram-weaver"


def test_only_the_seals_of_a_text_are_changed():
    text = "---\nname: ada  # ada\nsealed_from:\n- ada\n- >-\n  ada,\n  bram\nother: {sealed_from: ada}\n---\n\nada [sealed-from: ada] [source: ada]\n"
    changed = map_seals(text, lambda ref: "0123" if ref == "ada" else ref)
    header = load_yaml(changed.split("---\n")[1])[0]
    assert header == {"name": "ada", "sealed_from": ["0123", "0123, bram"], "other": {"sealed_from": "ada"}}
    assert "name: ada  # ada\n" in changed and changed.endswith("\n\nada [sealed-from: 0123] [source: ada]\n")
    assert map_seals("no header\n", str.upper) == "no header\n"


# ------------------------------------------------------------------------- locks


def test_a_rename_goes_on_past_a_file_whose_lock_cannot_be_taken(tmp_path):
    data = str(tmp_path / "data")
    for name in ("Ada Lovelace", "Bram Example", "Dee"):
        tools.new("person", name, data_dir=data)
    store = Store(data)
    _asks(store, "people/ada-lovelace")
    _asks(store, "people/dee")
    lock = tmp_path / "data/people/ada-lovelace/.asks.yaml.lock"
    lock.unlink(missing_ok=True)
    lock.mkdir()  # no file, so it cannot be opened as one
    result = tools.rename("person:bram-example", "bram-weaver", data_dir=data)
    assert result["not_relinked"] == ["people/ada-lovelace/asks.yaml"]
    assert read_asks(store["people/dee"])[0]["to"] == "bram-weaver"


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
