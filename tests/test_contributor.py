"""How far a contributor is known (#139): read by handle, set by the operator only, and unknown whenever it is not certain."""

import json
import subprocess
import sys
import threading

import pytest

from acquaint import tools
from acquaint.contributor import CONTRIBUTOR_FILE
from acquaint.mcp import refs
from acquaint.records import dump_yaml, load_yaml
from acquaint.store import AcquaintError, Store


@pytest.fixture
def data(tmp_path):
    root = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=root)
    for handle in ("github:Octo-Ada", "email:ada@example.org"):
        tools.remember("ada-lovelace", handle, kind="identity", source="operator", data_dir=root)
    return root


def level(data, handle="github:octo-ada"):
    return tools.trust(handle, data_dir=data)["level"]


def test_a_level_is_read_by_any_handle_it_was_set_for(data):
    assert level(data) == "unknown"
    got = tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert (got["previous"], got["level"]) == ("unknown", "trusted")
    assert got["covers"] == ["github:octo-ada", "email:ada@example.org"]
    for handle in ("github:octo-ada", "github:@OCTO-ada", "email:Ada@example.org"):
        read = tools.trust(handle, data_dir=data)
        assert (read["ok"], read["level"], read["id"]) == (True, "trusted", "ada-lovelace")
        assert read["evidence"] == "operator"
    tools.trust_set("ada-lovelace", "known", data_dir=data)
    assert level(data) == "known"
    tools.trust_set("ada-lovelace", "unknown", data_dir=data)
    assert level(data) == "unknown"
    assert f"people/ada-lovelace/{CONTRIBUTOR_FILE}" not in Store(data).files


def test_a_handle_recorded_later_does_not_inherit_the_level(data):
    """Agents record handles; only the operator says whose contributions are trusted."""
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.remember("ada-lovelace", "github:mallory", kind="identity", source="operator", data_dir=data)
    read = tools.trust("github:mallory", data_dir=data)
    assert (read["ok"], read["level"], read["id"]) == (True, "unknown", "ada-lovelace")
    assert "acquaint trust-set ada-lovelace trusted" in read["reason"]
    assert level(data) == "trusted"
    assert "github:mallory" in tools.trust_set("ada-lovelace", "trusted", data_dir=data)["covers"]
    assert level(data, "github:mallory") == "trusted"


def test_what_is_not_certain_is_unknown(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    for handle in ("github:nobody", "@octo-ada", "Ada Lovelace", "gitlab:octo-ada"):
        read = tools.trust(handle, data_dir=data)
        assert (read["ok"], read["level"], read["id"]) == (False, "unknown", None), handle
    # two people with one handle
    tools.new("person", "Bram Example", data_dir=data)
    tools.remember("bram-example", "github:octo-ada", kind="identity", source="operator", data_dir=data)
    assert level(data) == "unknown"


def test_an_inactive_handle_is_unknown(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    files = Store(data).files
    path = "people/ada-lovelace/identities.yaml"
    identities = load_yaml(files[path])[0]["identities"]
    identities[0]["status"] = "retracted"
    files[path] = dump_yaml({"identities": identities})
    assert level(data) == "unknown"
    assert tools.trust_set("ada-lovelace", "trusted", data_dir=data)["covers"] == ["email:ada@example.org"]


def identities(data, change, person="ada-lovelace"):
    """Edit a person's handles by hand, as the operator does."""
    files, path = Store(data).files, f"people/{person}/identities.yaml"
    entries = load_yaml(files[path])[0]["identities"]
    files[path] = dump_yaml({"identities": change(entries)})


def test_a_handle_removed_and_recorded_again_is_not_covered_any_more(data):
    """A freed login can have a new owner, and an agent may record it."""
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    identities(data, lambda entries: entries[1:])
    found = tools.lint("ada-lovelace", data_dir=data)
    assert "contributor-cover" in {f["rule"] for f in found["warnings"]} and found["ok"]
    tools.remember("ada-lovelace", "github:@Octo-Ada", kind="identity", source="https://example.org/1", data_dir=data)
    assert level(data) == "unknown"
    assert level(data, "email:ada@example.org") == "trusted"  # the rest stands
    assert tools.trust_set("ada-lovelace", "trusted", data_dir=data)["newly_covered"] == [
        {"handle": "github:octo-ada", "evidence": "https://example.org/1"}
    ]


def test_a_handle_made_active_again_is_not_covered_any_more(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    identities(data, lambda entries: [{**entries[0], "status": "former"}, *entries[1:]])
    how = {"kind": "identity", "source": "a page", "reactivate": True, "data_dir": data}
    tools.remember("ada-lovelace", "github:octo-ada", **how)
    assert level(data) == "unknown"


def test_recording_a_handle_that_is_already_there_changes_nothing(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.remember("ada-lovelace", "github:octo-ada", kind="identity", source="a page", data_dir=data)
    assert level(data) == "trusted"


def test_one_handle_never_covers_another_that_is_almost_it(data):
    tools.remember("ada-lovelace", "github:@ mallory", kind="identity", source="a page", data_dir=data)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.remember("ada-lovelace", "github:mallory", kind="identity", source="a page", data_dir=data)
    assert level(data, "github:mallory") == "unknown"


def test_somebody_whose_handles_cannot_be_read_may_have_it_too(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.new("person", "Bram Example", data_dir=data)
    Store(data).files["people/bram-example/identities.yaml"] = "identities: [\n"
    read = tools.trust("github:octo-ada", data_dir=data)
    assert read["level"] == "unknown" and "bram-example" in read["reason"] and read["warnings"]
    with pytest.raises(AcquaintError, match="did not parse"):
        tools.trust_set("bram-example", "trusted", data_dir=data)


@pytest.mark.parametrize(
    ("old", "new"),
    [("identities:", "Identities:"), ("octo-ada", "octo-ad\ufffd"), ("  value: octo-ada\n", "  value: octo-ada\n  value: bram\n"),
     ("identities:", "identities: 3\nother:"), ("identities:", "identities:\n- octo-ada")],
)  # fmt: skip
def test_somebody_whose_handles_are_read_wrong_may_have_it_too(data, old, new):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.new("person", "Bram Example", data_dir=data)
    tools.remember("bram-example", "github:octo-ada", kind="identity", source="operator", data_dir=data)
    files, path = Store(data).files, "people/bram-example/identities.yaml"
    assert old in files[path]
    files[path] = files[path].replace(old, new, 1)
    assert level(data) == "unknown"
    with pytest.raises(AcquaintError, match="identities.yaml"):
        tools.trust_set("bram-example", "trusted", data_dir=data)
    files[path] = "identities:\n- platform: github\n  value: bram\n  note: a\n  note: b\n"
    assert level(data) == "trusted"  # what is there twice says nothing of whose it is


def test_no_rename_adds_a_handle_to_a_level(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.remember("ada-lovelace", "github:mallory", kind="identity", source="a comment", data_dir=data)
    tools.new("github", "octo-ada", data_dir=data)
    tools.rename("github:octo-ada", "mallory", data_dir=data)
    assert (level(data, "github:mallory"), level(data)) == ("unknown", "trusted")


def test_no_handle_is_recorded_while_the_level_cannot_be_read(data):
    """Mended later, the level would cover a handle that was recorded again since."""
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    files, path = Store(data).files, f"people/ada-lovelace/{CONTRIBUTOR_FILE}"
    good, had = files[path], files["people/ada-lovelace/identities.yaml"]
    files[path] = "<<<<<<< HEAD\n" + good
    with pytest.raises(AcquaintError, match="trust-set ada-lovelace unknown"):
        tools.remember("ada-lovelace", "github:mallory", kind="identity", source="a page", data_dir=data)
    assert files["people/ada-lovelace/identities.yaml"] == had
    tools.trust_set("ada-lovelace", "unknown", data_dir=data)
    tools.remember("ada-lovelace", "github:mallory", kind="identity", source="a page", data_dir=data)
    assert level(data, "github:mallory") == "unknown"


def test_a_level_taken_away_meanwhile_does_not_come_back(data, monkeypatch):
    from acquaint import contributor

    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    identities(data, lambda all_: all_[1:])
    real, other = contributor.dump_yaml, []

    def slow(found):
        if not other:
            args = ("ada-lovelace", "unknown")
            other.append(threading.Thread(target=tools.trust_set, args=args, kwargs={"data_dir": data}))
            other[0].start()
            other[0].join(0.5)  # it waits its turn
        return real(found)

    monkeypatch.setattr(contributor, "dump_yaml", slow)
    tools.remember("ada-lovelace", "github:octo-ada", kind="identity", source="a page", data_dir=data)
    other[0].join(10)
    assert level(data, "email:ada@example.org") == "unknown"


def test_a_group_with_the_same_id_and_handle_is_a_second_owner(data):
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.new("group", "Ada Lovelace", data_dir=data)
    tools.remember("group:ada-lovelace", "github:octo-ada", kind="identity", source="a page", data_dir=data)
    read = tools.trust("github:octo-ada", data_dir=data)
    assert (read["ok"], read["level"]) == (False, "unknown")


def test_raising_a_level_says_what_it_covers_that_it_did_not(data):
    first = tools.trust_set("ada-lovelace", "known", data_dir=data)
    assert [n["evidence"] for n in first["newly_covered"]] == ["operator", "operator"]
    assert "new since" not in first["summary"]
    tools.remember("ada-lovelace", "github:mallory", kind="identity", source="a comment", data_dir=data)
    raised = tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert raised["newly_covered"] == [{"handle": "github:mallory", "evidence": "a comment"}]
    assert "github:mallory (a comment)" in raised["summary"]
    assert "new since" not in tools.trust_set("ada-lovelace", "known", data_dir=data)["summary"]


@pytest.mark.parametrize(
    "text",
    [
        "trust: admin\ncovers: [github:octo-ada]\nsource: operator\n",
        "trust: trusted\ncovers: [github:octo-ada]\n",
        "trust: trusted\ncovers: [github:octo-ada]\nsource: a scraped page\n",
        "trust: trusted\nsource: operator\n",
        "trust: trusted\ncovers: github:octo-ada\nsource: operator\n",
        "trust: [trusted]\ncovers: [github:octo-ada]\nsource: operator\n",
        "trust: {a: 1}\ncovers: [github:octo-ada]\nsource: operator\n",
        "trust: known\ntrust: trusted\ncovers: [github:octo-ada]\nsource: operator\n",
        "- trusted\n",
        "trust: [\n",
    ],
)
def test_a_file_that_does_not_say_it_is_unknown_and_linted(data, text):
    Store(data).files[f"people/ada-lovelace/{CONTRIBUTOR_FILE}"] = text
    read = tools.trust("github:octo-ada", data_dir=data)
    assert read["level"] == "unknown" and read["warnings"]
    found = tools.lint("ada-lovelace", data_dir=data)
    assert "contributor-level" in {f["rule"] for f in found["errors"]}


def test_only_a_person_with_a_handle_has_a_level_and_only_by_exact_id(data):
    tools.new("project", "Heron", data_dir=data)
    tools.new("person", "Cleo Example", data_dir=data)
    for person, given in (
        ("heron", "trusted"),
        ("cleo-example", "trusted"),
        ("ada-lovelace", "admin"),
        ("Ada", "trusted"),
        ("nobody", "trusted"),
    ):
        with pytest.raises(AcquaintError):
            tools.trust_set(person, given, data_dir=data)
    assert level(data) == "unknown"


def test_a_model_can_read_a_level_and_never_set_one(data):
    assert "acquaint.tools:trust" in refs()
    assert "acquaint.tools:trust_set" not in refs()


def test_a_level_changes_nothing_of_what_somebody_may_be_told(data):
    before = tools.disclosure(["ada-lovelace"], data_dir=data)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert tools.disclosure(["ada-lovelace"], data_dir=data) == before


def test_from_the_command_line(data):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "acquaint", *args, "--data-dir", data], capture_output=True, text=True
        )

    assert run("trust-set", "ada-lovelace", "trusted").returncode == 0
    got = run("trust", "github:octo-ada", "--json")
    assert got.returncode == 0 and json.loads(got.stdout)["level"] == "trusted"
    stranger = run("trust", "github:stranger", "--json")
    assert stranger.returncode == 1 and json.loads(stranger.stdout)["level"] == "unknown"
