"""What a disclosure answer must say it could not read: a record's handles, and a seal that reaches nobody.

Built on the fixture store of ``test_disclosure_schema``. Everybody here is invented.
"""

import json

import pytest

from acquaint import tools
from acquaint.brief import audience_clearance
from acquaint.disclosure import disclose
from acquaint.records import dump_yaml
from acquaint.store import Store
from test_disclosure_schema import ADA, BRAM, HERON, TODAY, _edit_meta, build

RIVAL, CY = "orgs/rival", "people/cy"
PUBLIC = json.dumps({"ref": "github:example/app#12", "scope": "public", "complete": False, "readers": []})


def _handles(*values):
    return dump_yaml({"identities": [{"platform": "github", "value": v, "source": "operator"} for v in values]})


def _unreadable(store, *people, **options):
    return disclose(store, list(people), today=TODAY, **options)["gaps"]["unreadable"]


@pytest.mark.parametrize(
    "damaged",
    [
        "identities: [\n",  # no YAML
        "identities: ada-gh\n",  # no list
        "identities:\n- ada-gh\n",  # an entry that is no mapping
        "Identities:\n- {platform: github, value: ada-gh}\n",  # nothing under the name that is read
        "identities:\n- {platform: github, value: ada-gh}\nidentities: []\n",  # the last of two is read
    ],
)
def test_an_identities_file_that_loses_a_handle_is_reported(store, put, damaged):
    build(store, put)
    store.files[f"{ADA}/identities.yaml"] = damaged
    result = disclose(store, [], audience=PUBLIC, today=TODAY)
    assert "ada-gh" not in [v["term"] for v in result["vocabulary"]], "the handle is lost, which is what the gap is for"
    [gap] = result["gaps"]["unreadable"]
    assert gap.startswith(f"{ADA}/identities.yaml: ")


def test_a_readable_identities_file_or_none_is_no_gap(store, put):
    build(store, put)
    assert _unreadable(store, audience=PUBLIC) == []
    for text in (_handles("ada-gh"), "", "# nothing yet\n", "identities: []\n", "identities:\n"):
        store.files[f"{ADA}/identities.yaml"] = text
        assert _unreadable(store, audience=PUBLIC) == [], text


@pytest.mark.parametrize("extra", ["status: retracted, Status: x", "status: off", "status: a, status: b"])
def test_what_loses_no_handle_is_no_gap(store, put, extra):
    build(store, put)
    store.files[f"{ADA}/identities.yaml"] = f"identities:\n- {{platform: github, value: ada-gh, {extra}}}\n- {{platform: github, value: ''}}\n"
    result = disclose(store, [], audience=PUBLIC, today=TODAY)
    assert "ada-gh" in [v["term"] for v in result["vocabulary"]]
    assert result["gaps"]["unreadable"] == []


def test_a_number_read_as_another_is_a_gap(store, put):
    build(store, put)
    store.files[f"{ADA}/identities.yaml"] = "identities:\n- {platform: phone, value: 0123}\n"
    assert _unreadable(store, audience=PUBLIC) == [f"{ADA}/identities.yaml: 0123 is read as 83; quote it"]


@pytest.mark.parametrize("damaged", ["identities: [\n", "Identities: [cy-gh]\n"])
def test_a_stranger_may_be_whoever_has_a_file_that_is_read_wrong(store, put, damaged):
    """Cy is sealed off from Heron: a reader nobody knows may be Cy, as long as Cy's handles cannot be read."""
    build(store, put)
    put(store, CY, meta={"id": "cy", "name": "Cy"})
    _edit_meta(store, HERON, label="clear", sealed_from=["cy"])
    store.files[f"{CY}/identities.yaml"] = damaged
    reader = json.dumps({"ref": "email:x", "scope": "named", "complete": True, "readers": [{"channel": "github", "native_id": "cy-gh"}]})
    result = disclose(store, [], audience=reader, today=TODAY)
    assert "project:heron" in {v["entity"] for v in result["vocabulary"]}


def test_the_identities_of_any_record_count_not_only_a_persons(store, put):
    build(store, put)
    store.files[f"{HERON}/identities.yaml"] = "identities: [\n"
    assert [g.split(":")[0] for g in _unreadable(store, "ada")] == [f"{HERON}/identities.yaml"]


def test_a_damaged_identities_file_changes_no_tier_and_withholds_nothing(store, put):
    build(store, put)
    before = disclose(store, ["ada", "bram"], today=TODAY)
    store.files[f"{HERON}/identities.yaml"] = "identities: [\n"
    after = disclose(store, ["ada", "bram"], today=TODAY)
    assert after["gaps"].pop("unreadable") and not before["gaps"].pop("unreadable")
    assert before == after


def _link(store, key, **fields):
    store.files[f"{key}/links.yaml"] = dump_yaml({"links": [{"to": "org:rival", "source": "operator", **fields}]})


def _rival_sealed(store, put):
    build(store, put)
    put(store, RIVAL, meta={"name": "Rival"})
    put(store, CY, meta={"name": "Cy Example"})
    _edit_meta(store, HERON, sealed_from=["org:rival"])


REACHES_NOBODY = ["project:heron: org:rival (nobody is linked to it)"]


def test_a_seal_on_an_org_with_nobody_linked_is_reported_and_withholds_nothing(store, put):
    _rival_sealed(store, put)
    result = disclose(store, ["ada"], projects=["heron"], today=TODAY)
    assert result["gaps"]["unresolved_seals"] == REACHES_NOBODY
    assert result["entities"]["project:heron"]["cleared"] == ["ada"] and result["seals"] == []


@pytest.mark.parametrize(
    ("fields", "reported"),
    [({}, []), ({"until": "2020-01-01"}, REACHES_NOBODY), ({"until": "next spring"}, []), ({"source": "a web page"}, [])],
)
def test_one_person_who_may_be_linked_now_is_somebody(store, put, fields, reported):
    _rival_sealed(store, put)
    _link(store, CY, **fields)
    assert disclose(store, ["ada"], today=TODAY)["gaps"]["unresolved_seals"] == reported


def test_somebody_whose_links_cannot_be_read_is_sealed_but_only_a_doubt(store, put):
    _rival_sealed(store, put)
    store.files[f"{CY}/links.yaml"] = "links: [\n"
    result = disclose(store, ["cy"], today=TODAY)
    assert result["seals"] == [{"entity": "project:heron", "from": "cy"}]
    assert result["gaps"]["unresolved_seals"] == REACHES_NOBODY


def test_a_seal_that_reaches_nobody_does_not_undo_the_one_beside_it(store, put):
    _rival_sealed(store, put)
    _edit_meta(store, HERON, sealed_from=["org:rival", "bram", "@nobody"])
    result = disclose(store, ["bram"], today=TODAY)
    assert result["seals"] == [{"entity": "project:heron", "from": "bram"}]
    assert result["gaps"]["unresolved_seals"] == ["project:heron: @nobody", *REACHES_NOBODY]


def test_writing_to_somebody_sealed_by_such_a_seal_is_refused(store, put):
    build(store, put)
    put(store, RIVAL, meta={"name": "Rival"})
    named = {"ref": "email:x", "scope": "named", "complete": True, "readers": ["bram"]}

    def refused():
        return audience_clearance(store, store[BRAM], audience=named, today=TODAY)[3]

    assert refused() is False
    _edit_meta(store, BRAM, sealed_from=["org:rival"])
    assert refused() is True


NAMED = {"ref": "email:x", "scope": "named", "complete": True, "readers": ["bram"]}


@pytest.mark.parametrize("damaged", ["identities: [\n", "identities:\n- {platform: github, value: 0123}\n"])
def test_a_lost_handle_closes_no_other_record_to_a_reader(store, put, damaged):
    """It says that a term may be missing, and nothing about who may be told what."""
    build(store, put)
    store.files[f"{ADA}/identities.yaml"] = damaged
    assert _unreadable(store, audience=json.dumps(NAMED))
    assert audience_clearance(store, store[BRAM], audience=NAMED, today=TODAY)[3] is False


def test_a_phone_number_without_quotes_is_no_gap(store, put):
    build(store, put)
    store.files[f"{ADA}/identities.yaml"] = "identities:\n- {platform: phone, value: +33612345678}\n-\n"
    assert _unreadable(store, audience=PUBLIC) == []


def _brief(data):
    return tools.brief("bram", audience=json.dumps(NAMED), data_dir=data)


def test_a_seal_made_in_advance_warns_only_about_its_own_record(tmp_path, put):
    store = Store(tmp_path)
    build(store, put)
    put(store, RIVAL, meta={"id": "rival", "name": "Rival"})
    warns = lambda: any("reaches nobody" in w for w in _brief(str(tmp_path))["warnings"])  # noqa: E731
    before = warns()
    _edit_meta(store, HERON, sealed_from=["org:rival"])
    assert warns() == before is False
    _edit_meta(store, BRAM, sealed_from=["org:rival"])
    assert warns() is True


def test_a_seal_in_odd_words_is_not_taken_for_one_that_reaches_nobody(store, put):
    from acquaint.brief import _undecided

    _rival_sealed(store, put)
    odd = "org:nowhere (nobody is linked to it)"
    _edit_meta(store, HERON, sealed_from=["org:rival", odd])
    result = disclose(store, ["ada"], today=TODAY)
    assert result["unresolved_seals"] == [
        {"entity": "project:heron", "seal": odd, "reaches_nobody": False},
        {"entity": "project:heron", "seal": "org:rival", "reaches_nobody": True},
    ]
    assert _undecided(result, "person:ada") == [f"project:heron: {odd}"], "nobody can say whom it seals"


def test_a_seal_written_twice_is_reported_once(store, put):
    _rival_sealed(store, put)
    _edit_meta(store, HERON, sealed_from=["org:rival", "org:rival"])
    result = disclose(store, ["ada"], projects=["heron"], today=TODAY)
    assert result["gaps"]["unresolved_seals"] == REACHES_NOBODY
    assert len(result["unresolved_seals"]) == 1


def test_a_reader_named_where_nobody_reads_it_may_be_whoever_s_file_it_is(store, put):
    build(store, put)
    _edit_meta(store, HERON, label="clear", sealed_from=["bram"])
    store.files[f"{BRAM}/identities.yaml"] = (
        "identities:\n- {platform: github, value: bram}\nolder: {github: old-bram}\n"
    )

    def above(reader):
        told = {"ref": "email:x", "scope": "named", "complete": True, "readers": [reader]}
        result = disclose(store, audience=told, projects=["heron"], today=TODAY)
        return result["entities"]["project:heron"]["above_unlisted_readers"]

    assert above("github:old-bram") is True
    assert above("github:somebody") is False
