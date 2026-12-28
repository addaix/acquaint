"""When a contributor level is in doubt, and when it is not: what counts as a handle that cannot be read, and who may add to a file that holds one.

Everybody here is invented.
"""

import os
import sys
import time
from pathlib import Path

import pytest

from acquaint import tools
from acquaint.contributor import CONTRIBUTOR_FILE, handles_of, unread_identities, unseen_identities
from acquaint.records import dump_yaml, load_yaml, rows_read_wrong
from acquaint.store import AcquaintError, Store

BRAM = "people/bram-example/identities.yaml"
ADA_LEVEL = f"people/ada-lovelace/{CONTRIBUTOR_FILE}"


@pytest.fixture
def data(tmp_path):
    """Ada is trusted by one handle; Bram has a record and no handle."""
    root = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=root)
    tools.new("person", "Bram Example", data_dir=root)
    record(root, "ada-lovelace", "github:octo-ada")
    tools.trust_set("ada-lovelace", "trusted", data_dir=root)
    return root


def record(data, who, handle, **how):
    return tools.remember(who, handle, kind="identity", source="a page", data_dir=data, **how)


def level(data, handle="github:octo-ada"):
    return tools.trust(handle, data_dir=data)["level"]


def files(data):
    return Store(data).files


def identity_errors(data, who="bram-example"):
    found = tools.lint(who, data_dir=data)["errors"]
    return {f["rule"] for f in found if f["file"] == "identities.yaml"}


# ------------------------------------------------------------ what is a doubt


ENTRY = "- platform: github\n  value: bram\n"
HARMLESS = {
    "nothing": "",
    "no entry": "identities: []\n",
    "a schema only": "schema: acquaint/identities/v1\n",
    "a comment only": "# none yet\n",
    "a number": "identities:\n- platform: telegram\n  value: 12345\n",
    "a list of entries": ENTRY,
    "a dash with nothing after it": f"identities:\n{ENTRY}-\n",
    "a list for something else": "identities: []\nseen: [{when: yesterday}]\n",
    "a list of merges that agree": "identities:\n- <<: [{platform: github, value: bram}, {value: bram, note: a}]\n",
    "a list of merges that is overridden": "identities:\n- <<: [{platform: github, value: x}, {value: y}]\n  value: bram\n",
    "a number that is overridden": "identities:\n- <<: {platform: github, value: 0123}\n  value: bram\n",
    "a note twice": f"identities:\n{ENTRY}  note: a\n  note: b\n",
    "a key twice deeper": f"identities:\n{ENTRY}  seen: {{value: 1, value: 2}}\n",
    "a merge that is overridden": f"base: &b {{platform: github, value: x}}\nidentities:\n- <<: *b\n  value: bram\n",
}
DOUBTS = {
    "a capital": f"Identities:\n{ENTRY}",
    "a capital beside the right one": f"identities: []\nIdentities:\n{ENTRY}",
    "another name": f"handles:\n{ENTRY}",
    "a scalar under another name": "github: bram\n",
    "Value": "identities:\n- platform: github\n  Value: octo-ada\n",
    "no value": "identities:\n- platform: github\n",
    "an empty value": "identities:\n- {platform: github, value: ' '}\n",
    "no platform": "identities:\n- value: octo-ada\n",
    "a list as the value": "identities:\n- {platform: github, value: [bram, octo-ada]}\n",
    "a value read as false": "identities:\n- {platform: github, value: no}\n",
    "Status": f"identities:\n{ENTRY}  Status: retracted\n",
    "a status read as false": f"identities:\n{ENTRY}  status: off\n",
    "a value twice": "identities:\n- platform: github\n  value: octo-ada\n  value: bram\n",
    "the list twice": f"identities:\n- {{platform: github, value: octo-ada}}\nidentities:\n{ENTRY}",
    "no list": "identities: github:bram\n",
    "no entry in the list": "identities: [octo-ada]\n",
    "no yaml": "identities: [\n",
    "a value twice in what is merged": "identities:\n- <<: {platform: github, value: octo-ada, value: bram}\n",
    "a value twice behind an anchor": "base: &b {platform: github, value: octo-ada, value: bram}\nidentities:\n- <<: *b\n",
    "a value twice in a merged list": "<<: {identities: [{platform: github, value: octo-ada, value: bram}]}\n",
    "two merges in one entry": "identities:\n- <<: {platform: github, value: octo-ada}\n  <<: {platform: github, value: bram}\n",
    "a value twice in a bare list": "- {platform: github, value: octo-ada, value: bram}\n",
    "a list of merges that do not agree": "identities:\n- <<: [{platform: github, value: bram}, {value: octo-ada}]\n",
    "entries under another name": "identities: []\nhandles:\n- {platform: github, value: octo-ada}\n",
    "one entry under another name": "identities:\nhandle: {platform: github, value: octo-ada}\n",
    "a list in itself": "identities: &a [*a]\n",
    "a tag that does not fit": "identities: !!int x\n",
}
#: Written without quotes, YAML reads each as another number.
NUMBERS = ("0xcafe", "0123", "0612345670", "12:30", "+33612345678", "1_000", "1.50")


@pytest.mark.parametrize("name", HARMLESS)
def test_an_oddity_that_hides_no_handle_is_no_doubt(data, name):
    files(data)[BRAM] = HARMLESS[name]
    assert unread_identities(Store(data)["people/bram-example"]) == []
    assert level(data) == "trusted"
    assert "unread-identity" not in identity_errors(data)


@pytest.mark.parametrize("name", DOUBTS)
def test_what_may_hide_a_handle_is_a_doubt_for_everybody_and_lint_says_so(data, name):
    files(data)[BRAM] = DOUBTS[name]
    read = tools.trust("github:octo-ada", data_dir=data)
    assert read["level"] == "unknown" and "people/bram-example/identities.yaml" in read["reason"]
    assert identity_errors(data), "lint reports whatever trust counts"


@pytest.mark.parametrize("typed", NUMBERS)
def test_a_number_that_is_not_read_as_it_was_typed_is_a_doubt(data, typed):
    record(data, "ada-lovelace", f"telegram:{typed}")
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert level(data, f"telegram:{typed}") == "trusted", "acquaint quotes it"
    files(data)[BRAM] = f"identities:\n- platform: telegram\n  value: {typed}\n"
    assert level(data, f"telegram:{typed}") == "unknown"
    assert level(data) == "trusted", "it can be no other handle"
    assert identity_errors(data) == {"unread-identity"}
    with pytest.raises(AcquaintError, match="quote it"):
        record(data, "bram-example", "email:bram@example.org")
    files(data)[BRAM] = f"identities:\n- platform: telegram\n  value: '{typed}'\n"
    assert unread_identities(Store(data)["people/bram-example"]) == []


def test_who_really_has_the_number_it_is_read_as_is_in_doubt_too(data):
    record(data, "bram-example", "github:51966")
    tools.trust_set("bram-example", "trusted", data_dir=data)
    assert level(data, "github:51966") == "trusted"
    files(data)[BRAM] = "identities:\n- platform: github\n  value: 0xcafe\n"
    assert level(data, "github:51966") == "unknown"


def test_a_word_that_is_read_as_nothing_is_lost(data):
    files(data)[BRAM] = "identities:\n- platform: github\n  value: null\n"
    assert unread_identities(Store(data)["people/bram-example"], lost_only=True)


def test_a_plus_that_is_not_read_loses_no_handle(data):
    files(data)[BRAM] = "identities:\n- platform: phone\n  value: +33612345678\n"
    assert unread_identities(Store(data)["people/bram-example"])
    assert not unread_identities(Store(data)["people/bram-example"], lost_only=True)


@pytest.mark.parametrize("merges", [1200, 1])
def test_a_long_chain_of_merges_is_followed_to_its_end(data, merges):
    chain = "b0: &b0 {platform: github, value: octo-ada, value: bram}\n"
    chain += "".join(f"b{n}: &b{n} {{<<: *b{n - 1}}}\n" for n in range(1, merges + 1))
    files(data)[BRAM] = f"{chain}identities:\n- <<: *b{merges}\n"
    assert level(data) == "unknown"


def test_a_platform_with_a_space_is_still_the_platform(data):
    files(data)[BRAM] = "identities:\n- {platform: 'GitHub ', value: octo-ada}\n"
    assert level(data) == "unknown", "two people have it"
    files(data)[BRAM] = "identities:\n- {platform: 'GitHub ', value: bram, status: retracted}\n"
    with pytest.raises(AcquaintError, match="reactivate"):
        record(data, "bram-example", "github:bram")


def test_only_what_may_lose_a_value_can_be_asked_for(data):
    bram = lambda: Store(data)["people/bram-example"]  # noqa: E731
    for name in ("no platform", "Status", "a status read as false", "an empty value"):
        files(data)[BRAM] = DOUBTS[name]
        assert unread_identities(bram()) and not unread_identities(bram(), lost_only=True), name
    for name in set(DOUBTS) - {"no platform", "Status", "a status read as false", "an empty value"}:
        files(data)[BRAM] = DOUBTS[name]
        assert unread_identities(bram(), lost_only=True), name


@pytest.mark.parametrize("folder", ["bram-example", "Bram Other"])
def test_a_link_to_nothing_is_a_doubt_in_a_record_and_beside_one(data, folder):
    path = Store(data).root / "people" / folder / "identities.yaml"
    path.parent.mkdir(exist_ok=True)
    try:
        path.symlink_to(path.parent / "nowhere.yaml")
    except OSError:
        pytest.skip("this system makes no links")
    assert level(data) == "unknown"
    if folder == "bram-example":
        assert len(unread_identities(Store(data)["people/bram-example"], lost_only=True)) == 1
        assert any("identities.yaml" in f["message"] for f in tools.lint(data_dir=data)["errors"])


def test_lost_bytes_count_in_what_says_whose_handle_it_is(data):
    path = Store(data).root / BRAM
    good = b"identities:\n- platform: github\n  value: bram\n  note: seen\n  status: active\n"
    for old, new, expected in (
        (b"seen", b"se\xffn", "trusted"),
        (b"identities:\n", b"# caf\xe9\nidentities:\n", "trusted"),
        (b"bram", b"br\xffm", "unknown"),
        (b"github", b"gith\xffb", "unknown"),
        (b"active", b"acti\xffe", "unknown"),
        (b"status", b"stat\xffs", "unknown"),
        (b"identities", b"identit\xffes", "unknown"),
    ):
        path.write_bytes(good.replace(old, new, 1))
        assert level(data) == expected, new
        assert identity_errors(data), "every one of them is a lint error"


def test_lint_says_a_key_nobody_reads_once(data):
    files(data)[BRAM] = DOUBTS["a capital"]
    found = [f for f in tools.lint("bram-example", data_dir=data)["errors"] if f["file"] == "identities.yaml"]
    assert {f["rule"] for f in found} == {"unread-identity"}
    files(data)[BRAM] = DOUBTS["no value"]
    assert identity_errors(data) == {"identity-incomplete"}, "what has a rule already is not said again"


# ------------------------------------------------- folders that are no record


@pytest.mark.parametrize("folder", ["people/Bram Other", "people/bram_other", "people/no-entry-file"])
def test_a_folder_that_is_no_record_may_have_the_handle(data, folder):
    path = f"{folder}/identities.yaml"
    if folder != "people/no-entry-file":
        files(data)[f"{folder}/PROFILE.md"] = "---\nname: Bram Other\n---\n"
    files(data)[path] = dump_yaml({"identities": [{"platform": "github", "value": "octo-ada"}]})
    read = tools.trust("github:octo-ada", data_dir=data)
    assert read["level"] == "unknown" and path in read["reason"]
    assert any(f["file"].startswith(folder) for f in tools.lint(data_dir=data)["errors"])
    files(data)[path] = "identities: []\n"
    assert level(data) == "trusted", "a folder without a handle hides none"
    for damaged in ("identities: [\n", "identities: &a [*a]\n", "identities: !!int x\n"):
        files(data)[path] = damaged
        assert level(data) == "unknown", damaged


@pytest.mark.parametrize(
    "path",
    ["people/identities.yaml", "people/team/bram/identities.yaml", "people/bram-example/identities.yml", "people/Bram Other/Identities.yaml"],
)
def test_a_file_of_handles_that_nothing_reads_is_a_doubt(data, path):
    files(data)[path] = dump_yaml({"identities": [{"platform": "github", "value": "octo-ada"}]})
    assert level(data) == "unknown" and tools.lint(data_dir=data)["errors"]


def test_a_file_a_record_keeps_for_itself_is_no_doubt(data):
    files(data)["people/bram-example/research/identities.yaml"] = dump_yaml({"identities": [{"platform": "github", "value": "octo-ada"}]})
    assert level(data) == "trusted"


def test_a_hidden_folder_is_nobodys(data):
    files(data)["people/.trash/identities.yaml"] = dump_yaml({"identities": [{"platform": "github", "value": "octo-ada"}]})
    assert level(data) == "trusted"


def test_the_same_in_memory():
    store = Store(files={"people/Bram Other/identities.yaml": "identities: [{platform: github, value: x}]\n"})
    assert len(unseen_identities(store)) == 1
    store.files["notes/drafts/identities.yaml"] = "identities: [{platform: github, value: x}]\n"
    assert len(unseen_identities(store)) == 1, "a folder of no kind holds no record"


# ------------------------------------------------ who may write to such a file


@pytest.mark.parametrize("name", ["a capital", "a value twice", "the list twice", "Value"])
def test_nothing_is_added_to_a_file_that_is_read_wrong(data, name):
    files(data)[BRAM] = DOUBTS[name]
    log = [p for p in files(data) if p.startswith("people/bram-example/log/")]
    with pytest.raises(AcquaintError, match="identities.yaml.*fix it before adding"):
        record(data, "bram-example", "email:bram@example.org")
    assert files(data)[BRAM] == DOUBTS[name] and level(data) == "unknown"
    assert [p for p in files(data) if p.startswith("people/bram-example/log/")] == log


def test_a_harmless_oddity_does_not_stop_it(data):
    files(data)[BRAM] = HARMLESS["a note twice"]
    record(data, "bram-example", "email:bram@example.org")
    assert handles_of(Store(data)["people/bram-example"]) == ["github:bram", "email:bram@example.org"]


def test_a_rename_leaves_a_file_that_is_read_wrong_alone(data):
    tools.new("project", "Heron", data_dir=data)
    linked = "  project: heron\n"
    wrong, right = DOUBTS["a value twice"] + linked, HARMLESS["a list of entries"] + linked
    files(data)[BRAM] = wrong
    files(data)["people/ada-lovelace/identities.yaml"] = right
    renamed = tools.rename("project:heron", "osprey", data_dir=data)
    assert files(data)[BRAM] == wrong and level(data) == "unknown"
    assert renamed["relinked"] == ["people/ada-lovelace/identities.yaml"]
    assert renamed["not_relinked"] == [BRAM] and BRAM in renamed["summary"], "it still has the old id, and that is said"
    assert "osprey" in files(data)["people/ada-lovelace/identities.yaml"]


# ---------------------------------------------------- whose level, and which


def test_a_stray_level_beside_a_project_does_not_stop_a_handle(data):
    tools.new("project", "Heron", data_dir=data)
    stray = f"projects/heron/{CONTRIBUTOR_FILE}"
    files(data)[stray] = "<<<<<<< HEAD\n"
    record(data, "project:heron", "github:heron-app")
    assert files(data)[stray] == "<<<<<<< HEAD\n"
    assert "contributor-level" in {f["rule"] for f in tools.lint("heron", data_dir=data)["errors"]}


@pytest.mark.parametrize("text", ["trust: unknown\n", "trust: unknown\nsource: me\ncovers:\n", "trust: unknown\ncovers: []\n"])
def test_unknown_written_by_hand_is_no_level_and_blocks_nothing(data, text):
    files(data)[ADA_LEVEL] = text
    read = tools.trust("github:octo-ada", data_dir=data)
    assert read["level"] == "unknown" and read["reason"] == "the operator set no level" and not read["warnings"]
    record(data, "ada-lovelace", "github:mallory")
    assert files(data)[ADA_LEVEL] == text
    files(data)["people/ada-lovelace/identities.yaml"] = "identities: []\n"
    files(data)[ADA_LEVEL] = text.replace("covers: []", "covers: [github:octo-ada]")
    rules = {f["rule"] for f in sum((tools.lint("ada-lovelace", data_dir=data)[k] for k in ("errors", "warnings")), [])}
    assert not rules & {"contributor-level", "contributor-cover"}


def test_unknown_written_by_hand_still_loses_a_handle_that_is_recorded_again(data):
    """Turned back into a level by hand, it must not cover a login that has a new owner since."""
    files(data)[ADA_LEVEL] = files(data)[ADA_LEVEL].replace("trusted", "unknown")
    files(data)["people/ada-lovelace/identities.yaml"] = "identities: []\n"
    record(data, "ada-lovelace", "github:octo-ada")
    files(data)[ADA_LEVEL] = files(data)[ADA_LEVEL].replace("unknown", "trusted")
    assert load_yaml(files(data)[ADA_LEVEL])[0]["trust"] == "trusted" and level(data) == "unknown"


def test_raising_from_a_hand_written_unknown_lists_every_handle_as_new(data):
    files(data)[ADA_LEVEL] = files(data)[ADA_LEVEL].replace("trusted", "unknown")
    got = tools.trust_set("ada-lovelace", "known", data_dir=data)
    assert got["previous"] == "unknown" and [n["handle"] for n in got["newly_covered"]] == ["github:octo-ada"]


# ------------------------------------------------------ what is there and not read


BESIDE = {
    "by platform": "handles: {github: octo-ada}\n",
    "by platform, in a list": "handles: [{github: octo-ada}]\n",
    "with its platform": "older: ['github:octo-ada']\n",
    "a name": "handles: ['@Octo-Ada']\n",
    "an address": "links: {page: https://example.org/octo-ada}\n",
    "as the key": "handles: {octo-ada: github}\n",
    "an entry": "handles: [{platform: github, value: octo-ada}]\n",
    "one entry": "handle: {platform: github, value: octo-ada}\n",
}


@pytest.mark.parametrize("listed", ["identities: []\n", f"identities:\n{ENTRY}"], ids=["no entry", "an entry"])
@pytest.mark.parametrize("name", BESIDE)
def test_a_handle_under_a_key_nobody_reads_is_in_doubt(data, name, listed):
    record(data, "ada-lovelace", "github:ada-too")
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    files(data)[BRAM] = listed + BESIDE[name]
    read = tools.trust("github:octo-ada", data_dir=data)
    assert read["level"] == "unknown" and "is not read" in read["reason"]
    others = "unknown" if "entry" in name else "trusted"
    assert level(data, "github:ada-too") == others, "an entry may be anybody's; a word is only itself"


def test_a_number_under_a_key_nobody_reads_counts_as_it_was_typed(data):
    record(data, "ada-lovelace", "telegram:0123")
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    files(data)[BRAM] = f"identities:\n{ENTRY}handles: {{telegram: 0123}}\n"
    assert level(data, "telegram:0123") == "unknown" and level(data) == "trusted"


@pytest.mark.parametrize(
    "line",
    [b"# hers\xff- {platform: github, value: octo-ada}", b"- *ada", b"# hers\xff- *ada", b"# hers\xff  - platform: github"],
)
def test_an_entry_after_a_lost_byte_is_a_doubt(data, line):
    path = Store(data).root / BRAM
    path.write_bytes(b"ada: &ada {platform: github, value: ada-too}\nidentities:\n" + ENTRY.encode() + line + b"\n")
    assert level(data) == ("trusted" if line == b"- *ada" else "unknown")
    assert bool(unread_identities(Store(data)["people/bram-example"])) == (b"\xff" in line)


def test_what_an_entry_overrides_is_no_doubt_however_it_is_merged(data):
    for merged in (
        "{platform: github, value: x, value: y}",
        "{<<: [{value: x}, {value: y}], platform: github}",
        "{<<: {<<: {value: 0123}}, platform: github}",
    ):
        files(data)[BRAM] = f"identities:\n- <<: {merged}\n  value: bram\n"
        assert unread_identities(Store(data)["people/bram-example"]) == [], merged
        files(data)[BRAM] = f"identities:\n- <<: {merged}\n"
        assert level(data, "github:octo-ada") == ("trusted" if "0123" in merged else "unknown"), merged
    files(data)[BRAM] = "identities:\n- <<: {<<: {platform: github}, <<: {value: x}}\n  value: bram\n"
    assert unread_identities(Store(data)["people/bram-example"]), "which platform is not overridden"


def test_many_entries_that_merge_one_long_chain_are_read_in_a_moment(data):
    chain = "b0: &b0 {platform: github}\n" + "".join(
        f"b{n}: &b{n} {{<<: [*b{n - 1}, *b0]}}\n" for n in range(1, 301)
    )
    entries = "".join(f"- {{<<: *b300, value: bram{n}}}\n" for n in range(50))
    start = time.process_time()
    assert rows_read_wrong(f"{chain}identities:\n{entries}", "identities", ("platform", "value", "status")) == []
    assert time.process_time() - start < 4  # it takes about half a second, and took more than eight


@pytest.fixture
def closed(data, tmp_path):
    """A way to make a folder that nobody may list, opened again at the end."""
    made = []

    def close(folder):
        folder.mkdir(parents=True, exist_ok=True)
        made.append(folder)
        folder.chmod(0)
        if os.access(folder, os.R_OK):
            pytest.skip("this user, or this system, lists every folder")

    yield close
    for folder in made:
        folder.chmod(0o755)


@pytest.mark.parametrize("where", ["people/bram-other", "people/bram-example", "people/linked", "people/bram-example/linked"])
def test_a_folder_that_may_not_be_listed_is_a_doubt(data, tmp_path, closed, where):
    folder = Store(data).root / where
    if "linked" in where:
        closed(tmp_path / ".elsewhere")
        folder.symlink_to(tmp_path / ".elsewhere")
    else:
        closed(folder)
    assert Store(data).orphans() == [where]
    kept_by_a_record = where.count("/") == 2
    assert level(data) == ("trusted" if kept_by_a_record else "unknown")
    assert [f["file"] for f in tools.lint(data_dir=data)["errors"] if f["rule"] == "no-entry-file"] == [where]
    with pytest.raises(AcquaintError, match="cannot read"):
        Store(data).snapshot()


# ---------------------------------------------- what is written where nobody reads it

HUB = "github" + ".com"
GMAIL = "gmail" + ".com"  # its dots and tags count for nothing
ONE_ENTRY = "identities:\n- platform: github\n  value: bram\n"
NAMED_ELSEWHERE = {
    "as a key": ("octo-ada: github\n", "github:octo-ada"),
    "as a whole key": ("github:octo-ada:\n", "github:octo-ada"),
    "at the end of a sentence": ("notes: Bram is octo-ada.\n", "github:octo-ada"),
    "in an address": ("notes: see https://octo-ada.example.org\n", "github:octo-ada"),
    "as an email with a tag": (f"notes: write to a.dax+x@{GMAIL}!\n", f"email:ada.x@{GMAIL}"),
    "as a spaced number": ("notes: he is +33 6 12 34 56 78 there\n", "telegram:33612345678"),
    "as a number with a zero in brackets": ("notes: he is +33 (0)6 12 34 56 78\n", "telegram:33612345678"),
    "under a schema and an alias": ("schema: &s octo-ada\nnotes: *s\n", "github:octo-ada"),
    "with emphasis": ("notes: he is _octo-ada_ there\n", "github:octo-ada"),
    "under the schema": ("schema: [octo-ada]\n", "github:octo-ada"),
}


@pytest.fixture
def more(data):
    for handle in (f"email:ada.x@{GMAIL}", "telegram:33612345678", "phone:+33612345678"):
        record(data, "ada-lovelace", handle)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    return data


@pytest.mark.parametrize("name", NAMED_ELSEWHERE)
def test_a_handle_named_beside_the_entries_is_in_doubt_and_lint_names_the_key(more, name):
    beside, handle = NAMED_ELSEWHERE[name]
    files(more)[BRAM] = ONE_ENTRY + beside
    assert level(more, handle) == "unknown"
    found = tools.lint("bram-example", data_dir=more)
    assert not found["errors"] and "unread-key" in {w["rule"] for w in found["warnings"]}


@pytest.mark.parametrize(
    "beside",
    ["notes: none yet\n", "updated: 2026-12-24\n", "updated: 2026-12-24T10:00:00Z\n", "notes: my-octo-ada-fan\n", "scores: [{value: 3}]\n"],
)
def test_what_names_no_handle_beside_the_entries_is_no_doubt(more, beside):
    files(more)[BRAM] = ONE_ENTRY + beside
    assert level(more) == "trusted"
    files(more)[BRAM] = "identities: []\n"
    files(more)["people/bram-example/identities.yml"] = "identities: []\n" + beside
    assert level(more) == "trusted"


OWN = "{platform: github, value: octo-ada, source: a page}"


@pytest.mark.parametrize(
    "text",
    [
        f"identities:\n- {OWN}\nnote: octo-ada is her work account\n",
        f"ada: &a {OWN}\nidentities:\n- *a\n",
        f"ada: &a {OWN}\nidentities:\n- <<: *a\n",
    ],
)
def test_a_person_s_own_file_may_name_their_handle_again(data, text):
    files(data)["people/ada-lovelace/identities.yaml"] = text
    assert level(data) == "trusted"


@pytest.mark.parametrize(
    "entry, handle, doubt",
    [
        (f"{{platform: github, value: https://{HUB}/octo-ada}}", "github:octo-ada", True),
        ("{platform: github, value: 'bram, octo-ada'}", "github:octo-ada", True),
        ("{platform: github, value: 'github:octo-ada'}", "github:octo-ada", True),
        ("{platform: 'github:octo-ada', value: bram}", "github:octo-ada", True),
        ("{platform: github login, value: octo-ada}", "github:octo-ada", True),
        (f"{{platform: web, value: 'https://{HUB}/octo-ada'}}", "github:octo-ada", True),
        ("{platform: phone, value: '+33-6-12-34-56-78'}", "phone:+33612345678", True),
        ("{platform: phone, value: '0033612345678'}", "phone:+33612345678", True),
        (f"{{platform: github, value: https://{HUB}/bram}}", "github:octo-ada", False),
        ("{platform: web, value: 'https://octo-ada.example.org'}", "github:octo-ada", False),
        ("{platform: slack, value: Octo-Ada Example}", "github:octo-ada", False),
        ("{platform: github, value: octo-ada/loom}", "github:octo-ada", False),
        ("{platform: github, value: octo-ada/loom/issues}", "github:octo-ada", False),
        ("{platform: github, value: users/octo-ada}", "github:octo-ada", True),
        ("{platform: matrix, value: '@octo-ada:example.org'}", "matrix:octo-ada", True),
        (f"{{platform: web, value: 'https://{HUB}/sponsors/octo-ada'}}", "github:octo-ada", True),
        ("{platform: web, value: www.example.org/ada/}", "web:https://example.org/ada", True),
        ("{platform: slack, value: T0XYZ/U0ABC123}", "slack:U0ABC123", True),
        ("{platform: phone, value: 0612-34-56-78}", "phone:0612345678", True),
        (f"{{platform: email, value: ada.x@googlemail{'.com'}}}", f"email:adax@{GMAIL}", True),
        ("{platform: github, value: 'github:octo-ada', status: retracted}", "github:octo-ada", False),
    ],
)
def test_an_entry_in_other_words_is_a_doubt_about_the_handles_it_names(more, entry, handle, doubt):
    files(more)[BRAM] = f"identities:\n- {entry}\n"
    assert level(more, handle) == ("unknown" if doubt else "trusted")


@pytest.mark.parametrize(
    "recorded, asked, doubt",
    [
        # an address on a host that does not have the platform's name
        ("web:https://t.me/ada", "telegram:ada", True),
        ("web:t.me/ada?start=1", "telegram:ada", True),
        ("web:ada.t.me", "telegram:ada", True),
        ("web:https://x.com/Ada", "twitter:ada", True),
        ("web:https://x.com/ada", "x:ada", True),
        ("web:https://twitter.com/ada", "x:ada", True),
        ("web:https://octo-ada.github.io", "github:octo-ada", True),
        ("web:https://octo-ada.github.io/", "github:octo-ada", True),
        ("web:octo-ada.github.io", "github:octo-ada", True),
        ("web:https://wa.me/33612345678", "whatsapp:+33612345678", True),
        ("web:https://bsky.app/profile/ada.example.org", "bluesky:ada.example.org", True),
        ("web:https://t.me/bram", "telegram:ada", False),
        ("web:https://at.me/ada", "telegram:ada", False),
        ("web:https://t.me.example.org/ada", "telegram:ada", False),
        ("web:https://xx.com/ada", "twitter:ada", False),
        ("web:https://t.me/ada", "github:ada", False),
        ("web:https://octo-ada.github.io/loom", "github:octo-ada", False),
        # one platform with two names
        ("x:ada", "twitter:ada", True),
        ("twitter:Ada", "x:ada", True),
        ("x:bram", "twitter:ada", False),
        # a domain name as the handle
        ("bluesky:ada.example.org", "bluesky:ada", True),
        ("bluesky:ada", "bluesky:ada.example.org", True),
        ("bluesky:ada.example.net", "bluesky:ada.example.org", False),
        ("bluesky:bram.example.org", "bluesky:ada", False),
        ("bluesky:bram.ada.example.org", "bluesky:ada", False),
        # a number with and without the code of its country
        ("phone:0612345678", "phone:+33612345678", True),
        ("phone:06 12 34 56 78", "phone:0033612345678", True),
        ("phone:+33612345678", "phone:0612345678", True),
        ("phone:+33 (0)6 12 34 56 78", "phone:0612345678", True),
        ("phone:(212) 555-0123", "phone:+12125550123", True),
        ("phone:89125550123", "phone:+79125550123", True),
        ("phone:+79125550123", "phone:89125550123", True),
        ("phone:06 30 555 0123", "phone:+36305550123", True),
        ("phone:+44612345678", "phone:+33612345678", False),
        ("phone:+44 612 345 678", "phone:+33612345678", False),
        ("phone:0712345678", "phone:+33612345678", False),
        ("phone:+33712345678", "phone:0612345678", False),
        ("phone:345678", "phone:+33612345678", False),
        # one number on two platforms
        ("phone:+33 6 12 34 56 78", "whatsapp:+33612345678", True),
        ("whatsapp:33612345678", "phone:+33612345678", True),
        ("signal:0612345678", "whatsapp:+33612345678", True),
        ("phone:+33612345679", "whatsapp:+33612345678", False),
        ("github:33612345678", "phone:+33612345678", False),
        ("telegram:12345", "phone:12345", False),
        ("telephone:+33612345678", "phone:+33612345678", True),
        ("work_phone:0612345678", "phone:+33612345678", True),
        ("sms:+33612345678", "imessage:0612345678", True),
        ("tg:33612345678", "phone:+33612345678", True),
        ("web:https://wa.me/33612345678", "phone:+33612345678", True),
        ("web:https://t.me/+33612345678", "phone:0612345678", True),
        ("web:tel:+33612345678", "phone:+33612345678", True),
        ("web:https://example.org/33612345678", "phone:+33612345678", False),
        # a number in one word, or as an email is written
        ("whatsapp:33612345678@example.org", "whatsapp:+33612345678", True),
        ("whatsapp:33612345678@example.com", "phone:+33612345678", True),
        ("phone:+12125550123x45", "phone:+12125550123", True),
        ("telegram:ada1234567", "phone:01234567", False),
        # the 0 that is dialled at home, after the code of the country
        ("phone:+33 06 12 34 56 78", "phone:+33612345678", True),
        ("phone:+33612345678", "phone:+33 (06) 12 34 56 78", True),
        ("phone:0033 0612345678", "phone:0612345678", True),
        ("phone:+33 ( 0 ) 612345678", "phone:+33612345678", True),
        ("phone:+353871234567", "phone:087 123 4567", True),
        ("phone:0501234567", "phone:+971501234567", True),
        ("phone:80291234567", "phone:+375291234567", True),
        ("phone:8 601 23456", "phone:+37060123456", True),
        ("phone:+37060123456", "phone:8 601 23456", True),
        ("phone:011 33 6 12 34 56 78", "phone:+33612345678", True),
        ("phone:33612345678", "phone:0612345678", True),
        ("phone:6123456", "phone:+3546123456", True),
        ("phone:612345", "phone:+290612345", False),
        # more than one number, and an extension, on either side
        ("phone:0612345678 / 0712345678", "phone:+33712345678", True),
        ("phone:+33712345678", "phone:0612345678 / 0712345678", True),
        ("phone:+33612345678", "phone:+33612345678 ext 4", True),
        ("phone:0612345678 0712345678", "phone:+33612345678", True),
        ("phone:since 2026-12-24 0612345678", "phone:+33612345678", True),
        ("phone:\u0660\u0666\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668", "phone:+33612345678", True),
        # another number that ends the same
        ("phone:+1 415 555 0123", "phone:2125550123", False),
        ("phone:+1 415 555 0123", "phone:+1 212 555 0123", False),
        ("phone:0799912345678", "phone:+33612345678", False),
        ("phone:+44/612345678", "phone:+33612345678", False),
        ("phone:+612345678 ext 1", "phone:0612345678 ext 2", False),
        # one number after another, or after something else
        ("phone:12, 612345678", "phone:+33612345678", True),
        ("phone:2 0612345678", "phone:+33612345678", True),
        ("phone:+33612345678 712345678", "phone:+33712345678", True),
        ("phone:0612345678 ext 4", "phone:612 345 678 ext 5", True),
        ("phone:01133612345678", "phone:0612345678", True),
        ("phone:since 2026-12-24", "phone:20261224", False),
        *((f"{platform}:0612345678", "phone:+33612345678", True) for platform in ("mobile", "landline", "wa", "telegram", "facetime", "viber", "tel", "cell", "fax")),
        ("reddit:0612345678", "phone:+33612345678", False),
        # colleagues on one exchange, or in one block of numbers
        ("phone:+33 6 12 34 56 79", "phone:+33 6 12 34 56 78", False),
        ("phone:06 12 34 56 79", "phone:06 12 34 56 78", False),
        ("phone:+1 212 555 0199", "phone:+1 212 555 0123", False),
        ("phone:+44 20 7946 0456", "phone:+44 20 7946 0123", False),
        ("whatsapp:+49 171 234 5679", "phone:+49 171 234 5678", False),
        # a number with something short after it
        ("phone:0612345678 / 79", "phone:+33612345678", True),
        ("phone:0612345678 (24/7)", "phone:+33612345678", True),
        ("phone:06 12 34 56 78 - 12", "phone:+33612345678", True),
        ("phone:+33612345678", "phone:+33612345678 12", True),
        ("phone:0612345678", "phone:+33612345678 2026", True),
        ("phone:+33 6 12 34 56 78 #4", "phone:0612345678", True),
        ("phone:06 12 34 56 78 07 12 34 56 79", "phone:+33612345678", True),
        ("phone:+45 7783-90-13", "whatsapp:+4577839013", True),
        ("phone:493333520", "phone:+49 3333520", True),
        *((f"{platform}:0612345678", "phone:+33612345678", True) for platform in ("whatsapp-business", "home", "contact", "text", "line", "wechat")),
        ("web:https://chat.whatsapp.net/33612345678", "phone:+33612345678", True),
        ("npm:discord.js", "npm:discord", False),
        ("codeberg:https://codeberg.org:443/@octo-ada/loom", "codeberg:octo-ada", True),
        ("bsky:ada", "bluesky:ada", True),
        ("bluesky:ada.example.org", "bsky:ada.example.org", True),
        # hosts, however they are written
        ("web:https://discord.gg/ada", "discord:ada", True),
        ("web:https://fb.me/ada", "facebook:ada", True),
        ("web:https://m.me/ada", "facebook:ada", True),
        ("web:https://ig.me/ada", "instagram:ada", True),
        ("web:https://ghcr.io/octo-ada", "github:octo-ada", True),
        ("web:https://raw.githubusercontent.com/octo-ada", "github:octo-ada", True),
        ("web:ada.medium.com", "medium:ada", True),
        ("web:https://x.org/ada", "x:ada", True),
        ("web:https://foo-x.com/ada", "x:ada", True),
        ("web:https://t.me./ada", "telegram:ada", True),
        ("web:https://t.me:443/ada", "telegram:ada", True),
        ("web:https://codeberg.org:443/octo-ada", "codeberg:octo-ada", True),
        ("web:www.octo-ada.github.io", "github:octo-ada", True),
        ("web:https://t.me/%61da", "telegram:ada", True),
        ("web:https://t%2Eme/ada", "telegram:ada", True),
        ("web:https://telegram.me/ada", "telegram:ada", True),
        ("web:https://fb.com/ada", "facebook:ada", True),
        ("web:https://messenger.com/t/ada", "facebook:ada", True),
        ("web:https://instagr.am/ada", "instagram:ada", True),
        ("web:https://hf.co/ada", "huggingface:ada", True),
        ("web:https://discordapp.com/ada", "discord:ada", True),
        ("web:https://youtu.be/ada", "youtube:ada", True),
        ("web:https://lnkd.in/ada", "linkedin:ada", True),
        ("web:https://signal.me/#p/+33612345678", "signal:+33612345678", True),
        ("web:ada.gitlab.io", "gitlab:ada", True),
        ("web:ada.bsky.social", "bluesky:ada.bsky.social", True),
        ("web:ada.substack.com", "substack:ada", True),
        ("web:ada.tumblr.com", "tumblr:ada", True),
        ("web:https://ada.example.com", "github:ada", False),
        ("bluesky:https://bsky.app/profile/ada", "bluesky:ada.example.org", True),
        ("web:https://bsky.app/profile/ada.example.org", "bluesky:@ada", True),
        ("bluesky:ada, bram", "bluesky:ada.example.org", True),
        ("bsky:ada.example.org", "bluesky:ada", True),
        ("twitter:@Ada", "x:ada", True),
        # several words may be a name or two handles: when it is not sure, it is a doubt
        ("slack:Ada Byron", "slack:ada", True),
        ("github:Will Example", "github:will", True),
        ("slack:Ada Byron", "github:ada", False),
    ],
)
def test_a_handle_that_somebody_else_may_have_in_another_form_is_in_doubt(data, recorded, asked, doubt):
    record(data, "ada-lovelace", asked)
    record(data, "bram-example", recorded)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    read = tools.trust(asked, data_dir=data)
    assert read["level"] == ("unknown" if doubt else "trusted"), read["reason"]


SHORT_NAMES = [("gh", "github"), ("ig", "instagram"), ("fb", "facebook"), ("tg", "telegram"), ("x", "twitter"), ("bsky", "bluesky")]


@pytest.mark.parametrize("names", [*SHORT_NAMES, *((long, short) for short, long in SHORT_NAMES)], ids=":".join)
def test_one_platform_with_two_names_is_one_platform(data, names):
    """For whoever is asked about, and for a reader who is named by the other name."""
    from acquaint.disclosure import _resolve_reader

    recorded, asked = names
    record(data, "bram-example", f"{recorded}:Bram")
    assert _resolve_reader(Store(data), f"{asked}:bram") == (None, "unrecorded", ["people/bram-example"])
    assert _resolve_reader(Store(data), f"{asked}:ada") == (None, "unrecorded", [])
    record(data, "ada-lovelace", f"{asked}:bram")
    record(data, "ada-lovelace", f"{asked}:ada")
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert level(data, f"{asked}:bram") == "unknown" and level(data, f"{asked}:ada") == "trusted"


@pytest.mark.parametrize(
    "recorded, asked, doubt",
    [
        # a dot is a part of a handle there, under either name of the platform
        ("instagram:ada.page", "instagram:ada", False),
        ("ig:ada.page", "instagram:ada", False),
        ("instagram:ada", "ig:ada.page", False),
        ("ig:ada.page", "instagram:ada.page", True),
        ("facebook:ada.byron.3", "fb:ada.byron.3", True),
        ("fb:ada.byron.3", "facebook:ada.byron", False),
        ("ig:@Ada", "instagram:ada", True),
        ("tg:ada_", "telegram:ada", False),
        ("ig:ada", "facebook:ada", False),
        ("gh:ada", "gitlab:ada", False),
        ("gh:ada@example.org", "github:ada@example.org", True),
        # a number, an address, two handles
        ("tg:12345", "telegram:12345", True),
        ("telegram:33612345678", "tg:33612345678", True),
        ("gh:https://github.com/octocat", "github:octocat", True),
        ("gh:octocat.github.io", "github:octocat", True),
        ("github:https://github.com/octocat", "gh:octocat", True),
        ("web:https://github.com/octocat", "gh:octocat", True),
        ("web:https://t.me/ada", "tg:ada", True),
        ("telegram:ada.t.me", "telegram:ada", True),
        ("tg:ada.t.me", "telegram:ada", True),
        ("gh:bram, octocat", "github:octocat", True),
        ("gh:github.com/octocat", "github:octocat", True),
        ("gh:github.com/octocat", "gh:octocat", True),
        ("github:github.com/octocat", "gh:octocat", True),
        ("github:github.com/octocat", "github:octocat", True),
        ("gh:x.com/ada", "x:ada", True),
        # another host is no owner, whatever the platform it is of
        ("gh:codeberg.org/ada", "codeberg:ada", True),
        ("gh:bitbucket.org/ada", "bitbucket:ada", True),
        ("gh:reddit.com/u/ada", "reddit:ada", True),
        ("gh:keybase.io/ada", "keybase:ada", True),
        ("codeberg:codeberg.org/ada", "codeberg:ada", True),
        ("docker:docker.io/ada", "docker:ada", True),
        ("gh:ghcr.io/octocat", "github:octocat", True),
        # an image, a model or a repository at such a host names nobody
        ("docker:ghcr.io/octocat/loom", "github:octocat", False),
        ("docker:docker.io/ada/loom", "docker:ada", False),
        ("docker:hub.docker.com/r/ada/loom", "docker:ada", False),
        ("docker:registry.gitlab.com/ada/loom", "gitlab:ada", False),
        ("huggingface:hf.co/ada/loom", "huggingface:ada", False),
        ("huggingface:hf.co/spaces/ada/loom", "huggingface:ada", False),
        ("huggingface:https://hf.co/spaces/ada", "huggingface:ada", True),
        ("huggingface:https://hf.co/datasets/ada", "huggingface:ada", True),
        ("docker:index.docker.io/ada/loom", "docker:ada", False),
        ("docker:hub.docker.com/repository/docker/ada/loom", "docker:ada", False),
        ("github:raw.githubusercontent.com/octocat/loom/main/x.md", "github:octocat", False),
        ("github:codeload.github.com/octocat/loom/zip/main", "github:octocat", False),
        ("github:ghcr.io/octocat/loom", "gh:octocat", False),
        ("github:api.github.com" "/repos/octocat/loom", "github:octocat", False),
        ("gh:https://github.com/octocat/loom", "github:octocat", False),
        # no handle there has a dot or a sign: mistyped, or more than a handle
        ("x:ada.b", "twitter:ada", True),
        ("twitter:ada.", "x:ada", True),
        ("x:#ada", "twitter:ada", True),
        ("x:ada_", "twitter:ada", False),
        ("twitter:_ada_", "x:ada", False),
        # a repository names nobody
        ("gh:octocat/loom", "github:octocat", False),
        ("github:octocat/loom", "gh:octocat", False),
        ("gh:users/octocat", "github:octocat", True),
    ],
)
def test_a_short_name_of_a_platform_reads_its_handles_as_the_long_one_does(data, recorded, asked, doubt):
    record(data, "ada-lovelace", asked)
    record(data, "bram-example", recorded)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    read = tools.trust(asked, data_dir=data)
    assert read["level"] == ("unknown" if doubt else "trusted"), read["reason"]


def test_a_person_s_own_handle_under_both_names_is_no_doubt(data):
    for own in ("gh:ada", "github:ada"):
        record(data, "ada-lovelace", own)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert level(data, "gh:ada") == level(data, "github:ada") == "trusted"
    assert unread_identities(Store(data)["people/ada-lovelace"]) == []
    record(data, "bram-example", "gh:bram")
    bram = Store(data)["people/bram-example"]
    assert unread_identities(bram, value="bram", platform="gh") == []
    (said,) = unread_identities(bram, value="bram", platform="github")
    assert "'gh:bram'" in said and "another name of its platform" in said


def test_a_value_with_very_many_numbers_may_hold_any_and_takes_no_time():
    from acquaint.contributor import _names_number

    many = ", ".join(f"+3361{n:07}" for n in range(5000))
    started = time.perf_counter()
    assert _names_number("06 99 99 99 99", many) is True
    assert time.perf_counter() - started < 1


def test_a_handle_that_is_read_plainly_is_no_doubt_and_one_with_an_at_sign_is_the_same(data):
    record(data, "bram-example", "phone:+33612345678")
    record(data, "bram-example", "bluesky:ada.example.org")
    entity = Store(data)["people/bram-example"]
    assert unread_identities(entity, value="+33612345678", platform="phone") == []
    assert unread_identities(entity, value="0612345678", platform="phone") != []
    assert unread_identities(entity, value="@ada", platform="bluesky") != []


@pytest.mark.parametrize("held, reader", [("x:bram", "twitter:bram"), ("phone:0612345678", "whatsapp:+33612345678"), ("web:https://x.org/bram", "x:bram")])
def test_a_reader_named_in_another_form_may_be_whoever_has_the_first_one(data, held, reader):
    from acquaint.disclosure import _resolve_reader

    record(data, "bram-example", held)
    key, problem, candidates = _resolve_reader(Store(data), reader)
    assert (key, problem, candidates) == (None, "unrecorded", ["people/bram-example"])


@pytest.mark.parametrize("asked", ["telegram:ada", "twitter:ada", "bluesky:ada", "whatsapp:+33612345678"])
def test_a_person_s_own_other_forms_are_no_doubt(data, asked):
    for own in ("web:https://t.me/ada", "x:ada", "bluesky:ada.example.org", "phone:0612345678", asked):
        record(data, "ada-lovelace", own)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert level(data, asked) == "trusted"


@pytest.mark.parametrize("note, doubt", [("06 12 34 56 78", True), ("+33612345678", True), ("06 12 34 56 79", False), ("2026-12-24", False)])
def test_a_number_in_a_note_counts_without_its_country_too(data, note, doubt):
    record(data, "ada-lovelace", "phone:+33612345678")
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    files(data)[BRAM] = ENTRY.replace("- ", "identities:\n- ", 1) + f"older: '{note}'\n"
    assert level(data, "phone:+33612345678") == ("unknown" if doubt else "trusted")


def test_a_file_is_read_once_for_all_the_handles_asked_and_again_when_it_changes(data, monkeypatch):
    from acquaint import contributor

    contributor.drop_kept_doubts()
    read, load = [], contributor.load_yaml_audited
    monkeypatch.setattr(contributor, "load_yaml_audited", lambda text: read.append(text) or load(text))
    note = "notes: Bram is {} on a site read once.\n"
    for name in ("ada-b", "ada-c"):
        files(data)[BRAM] = ONE_ENTRY + note.format(name)
        entity = Store(data)["people/bram-example"]
        named = [bool(unread_identities(entity, value=v, platform="github")) for v in ("ada-b", "ada-c", "ada-d")]
        assert named == [name == "ada-b", name == "ada-c", False]
    assert len(read) == 2
    tools.forget("people/bram-example", confirm=True, data_dir=data)
    assert contributor._unread.cache_info().currsize == 0, "nothing of a forgotten person is kept"


def test_a_long_text_takes_no_time_when_a_number_is_asked(data):
    files(data)[BRAM] = ONE_ENTRY + f"a: '{'0 6 1 2 ' * 20_000}'\nb: '{'+33 ' * 30_000}'\nc: '{'0' * 100_000}'\n"
    began = time.process_time()
    for value in ("+33612345678", "0612345678", "89125550123"):
        unread_identities(Store(data)["people/bram-example"], value=value, platform="phone")
    assert time.process_time() - began < 5


@pytest.mark.parametrize(
    "recorded",
    ["github:octo-ada/loom", f"web:https://{HUB}/octo-ada/loom", f"url:https://{HUB}/octo-ada/loom/issues?q=open",
     f"github:https://www.{HUB}/octo-ada/loom.git", f"repo:git@{HUB}:octo-ada/loom.git", f"web:git+https://{HUB}/octo-ada/loom",
     f"web:https://gist.{HUB}/octo-ada/0a1b2c", "web:https://octo-ada.github.io/loom/"],
)  # fmt: skip
def test_a_repository_that_is_recorded_is_no_doubt_about_its_owner(data, recorded):
    tools.new("project", "Loom", data_dir=data)
    record(data, "loom", recorded)
    assert level(data) == "trusted"


@pytest.mark.parametrize("platform", ["huggingface", "dockerhub", "gitlab", "npm"])
def test_what_somebody_owns_on_another_host_is_no_doubt_about_them(data, platform):
    record(data, "ada-lovelace", f"{platform}:octo-ada")
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    tools.new("project", "Loom", data_dir=data)
    record(data, "loom", f"{platform}:octo-ada/loom")
    assert level(data, f"{platform}:octo-ada") == "trusted"


@pytest.mark.parametrize(
    "asked, other",
    [
        ("email:lovelace@example.org", "email:ada.lovelace@example.org"),
        ("email:ada@example.org", "email:info+ada@example.org"),
        ("web:https://example.org/ada", "web:https://example.org/ada/loom"),
        (f"email:lovelace@{GMAIL}", f"email:ada.lovelace@{GMAIL}"),
        ("email:lace@example.org", "email:ada.love'lace@example.org"),
        ("slack:lovelace", "slack:bram.lovelace"),
        ("discord:ada", "discord:ada#1234"),
        ("telegram:ada", "telegram:ada_"),
        ("instagram:ada", "instagram:_ada"),
        ("github:ada", "github:ada-lovelace"),
        ("phone:+33612345678", "phone:+33612345679"),
    ],
)
def test_a_handle_that_has_another_in_it_is_no_doubt_about_that_one(data, asked, other):
    record(data, "ada-lovelace", asked)
    record(data, "bram-example", other)
    tools.trust_set("ada-lovelace", "trusted", data_dir=data)
    assert level(data, asked) == "trusted"


def test_a_mapping_that_only_names_a_platform_is_no_entry(data):
    files(data)[BRAM] = ONE_ENTRY + "settings: {platform: mastodon}\n"
    assert level(data) == "trusted"


@pytest.mark.parametrize(
    "line, doubt",
    [
        ("# Prénom: Bram", False),
        ("note: René-Jean", False),
        ("note: André - Lyon", False),
        ("# rencontré à 12:30", False),
        ("# évalué, value: high", False),
        ("# liste é - *important*", False),
        ("note: é octo-ada", True),
        ("# é- {platform: github, value: x}", True),
        ("# é- *ada", True),
    ],
)
def test_text_in_another_encoding_is_a_doubt_only_when_it_may_hold_an_entry(data, line, doubt):
    path = Path(data) / "people/bram-example/identities.yaml"
    path.write_bytes((ONE_ENTRY + line + "\n").encode("latin-1"))
    assert level(data) == ("unknown" if doubt else "trusted")


def test_a_write_never_changes_a_number_nobody_reads(data):
    text = ONE_ENTRY + "handles: {telegram: 0123}\n"
    files(data)[BRAM] = text
    with pytest.raises(AcquaintError, match="0123 would be written as 83"):
        record(data, "bram-example", "email:bram@example.org")
    assert files(data)[BRAM] == text
    files(data)[BRAM] = ONE_ENTRY + "handles: {telegram: '0123'}\n"
    record(data, "bram-example", "email:bram@example.org")
    assert "'0123'" in files(data)[BRAM]


@pytest.mark.parametrize("beside", ["version: 1.10\n", "share: 0.80\n", "n: 1_000\n", "on: 2026-12-24\n"])
def test_a_number_that_stays_the_same_number_stops_no_write(data, beside):
    files(data)[BRAM] = ONE_ENTRY + beside
    record(data, "bram-example", "email:bram@example.org")


def test_a_write_never_loses_what_a_repeated_key_holds(data):
    files(data)[BRAM] = ONE_ENTRY + "older: octo-ada\nolder: another\n"
    with pytest.raises(AcquaintError, match="'octo-ada' would be lost: a key is there twice"):
        record(data, "bram-example", "email:bram@example.org")


def test_a_write_never_loses_a_number_under_a_repeated_key(data):
    files(data)[BRAM] = ONE_ENTRY + "telegram: 33612345678\ntelegram: 44700900123\n"
    with pytest.raises(AcquaintError, match="'33612345678' would be lost: a key is there twice"):
        record(data, "bram-example", "email:bram@example.org")


def test_a_mapping_that_takes_from_another_stops_no_write(data):
    files(data)[BRAM] = ONE_ENTRY + "a: &a {x: 1}\nb: {<<: *a, x: 2}\n"
    record(data, "bram-example", "email:bram@example.org")


def test_a_long_text_takes_no_time_when_an_email_is_asked(data):
    files(data)[BRAM] = ONE_ENTRY + f"a: {'x' * 100_000}\nb: {'a.' * 50_000}\n"
    began = time.monotonic()
    unread_identities(Store(data)["people/bram-example"], value="ada@example.org", platform="email")
    assert time.monotonic() - began < 5


def test_a_long_line_after_a_lost_byte_takes_no_time(data):
    text = ONE_ENTRY + "# \ufffd" + "-*" * 20_000 + ",\n"
    began = time.monotonic()
    files(data)[BRAM] = text
    unread_identities(Store(data)["people/bram-example"], value="octo-ada", platform="github")
    assert time.monotonic() - began < 5


@pytest.mark.skipif(sys.platform == "win32", reason="folders are not closed this way")
@pytest.mark.parametrize("closed", ["lost+found", "backup/2025/private", "people/ada-lovelace/research/raw", "people/ada-lovelace/assets/raw"])
def test_a_closed_folder_that_can_hold_no_record_is_no_doubt(data, closed):
    folder = Path(data) / closed
    folder.mkdir(parents=True)
    folder.chmod(0)
    try:
        assert level(data) == "trusted" and Store(data).snapshot()
    finally:
        folder.chmod(0o755)


@pytest.mark.skipif(sys.platform == "win32", reason="folders are not closed this way")
@pytest.mark.parametrize("closed", ["teams", "teams/red", None])
def test_a_folder_of_a_kind_of_one_s_own_that_nobody_can_list_or_that_is_a_link(data, tmp_path_factory, closed):
    held = "identities: [{platform: github, value: octo-ada}]\n"
    if closed is None:
        elsewhere = tmp_path_factory.mktemp("elsewhere")
        (elsewhere / "red").mkdir()
        (elsewhere / "red" / "identities.yaml").write_text(held)
        (Path(data) / "groups").symlink_to(elsewhere)
        assert level(data) == "unknown" and tools.lint(data_dir=data)["errors"]
        return
    (Path(data) / "teams" / "red").mkdir(parents=True)
    folder = Path(data) / closed
    folder.chmod(0)
    try:
        if os.access(folder, os.R_OK):
            pytest.skip("this user may list any folder")
        assert level(data) == "unknown" and tools.lint(data_dir=data)["errors"]
    finally:
        folder.chmod(0o755)
