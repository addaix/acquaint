"""Caller mode, the findings of its second review: lint names whatever refuses a caller, one caller cannot use up another's notes, a real name is never taken for a handle, plain English words of a project's title, a store that changes while it is read, and notes written at the same time.

Everybody here is invented.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import acquaint
from acquaint import callers
from acquaint.brief import compose_brief
from acquaint.edit import append_observation
from acquaint.lint import lint_store
from acquaint.records import dump_yaml, join_frontmatter, parse_log
from acquaint.redact import Names, policy_words
from acquaint.resources import data_yaml
from acquaint.store import AcquaintError, Store
from test_callers import GUEST, config, run  # noqa: F401 - `config` is a fixture
from test_callers_review import _body, _fields_in_the_source, _store

LIMITS = data_yaml("callers.yaml")["limits"]
TWO = "".join(f'[callers.{name}]\nrecords = ["person:ada-lovelace"]\n' for name in (GUEST, "second-guest"))


def _on_disk(tmp_path, put, files=None) -> Store:
    store = Store(tmp_path / "data")
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, body="## Who\n- fine [source: operator]\n")
    if files is not None:
        store["people/ol"] = {"PROFILE.md": "---\nname: Osric Larkfield\n---\n", **files}
    return store


# --------------------------------------------- 1. lint says why a caller is refused

BAD_MD = "---\ntitle: Call: with x\n---\n- x\n"
#: Why a store refuses every caller: the file that is wrong, and what it holds.
REASONS = {
    "a broken header, sources": ("sources.md", BAD_MD),
    "a broken header, style": ("style.md", BAD_MD),
    "a broken header, views": ("views.md", BAD_MD),
    "a broken header, digest": ("digests/x.md", BAD_MD),
    "a broken header, a digest further down": ("digests/slack/x.md", BAD_MD),
    "a broken header, entry": ("PROFILE.md", BAD_MD),
    "a header that is a list": ("sources.md", "---\n- x\n---\n- x\n"),
    "a repeated key in a header": ("sources.md", "---\na: 1\na: 2\n---\n- x\n"),
    "a repeated key in a file": ("links.yaml", "links: []\nlinks: []\n"),
    "bytes that are not UTF-8": ("sources.md", b"---\ntitle: \xff\n---\n- x\n"),
    **{
        f"broken YAML, {name}": (name, "x: [")
        for name in ("identities.yaml", "links.yaml", "rules.yaml", "facts.yaml", "asks.yaml", "said.yaml", "contributor.yaml", "trust.yaml")
    },
    "identities that are no list": ("identities.yaml", "identities: {osric: github}\n"),
    "facts that are no facts": ("facts.yaml", "- x\n"),
    "facts that are a list": ("facts.yaml", "schema: x\nfacts: [x]\n"),
    "a name that is no text": ("PROFILE.md", "---\nname: No\n---\n"),
    "an alias that is no text": ("PROFILE.md", "---\nname: OL\naka: [2024]\n---\n"),
    "an identity that is no text": ("identities.yaml", "identities:\n- {platform: x, value: yes}\n"),
    "an unknown YAML file": ("identities.yml", "identities: []\n"),
    "another unknown YAML file": ("people.yaml", "people: []\n"),
    "an unknown YAML file further down": ("notes/names.yaml", "x: 1\n"),
    "an unknown YAML file in capitals": ("aliases.YAML", "x: 1\n"),
    "an unknown text file": ("aliases.txt", "Osric Larkfield\n"),
    "an unknown JSON file": ("identities.json", "{}"),
    "an unknown page": ("aliases.md", "- Osric Larkfield\n"),
    "a file without a type": ("aliases", "Osric Larkfield\n"),
    "an unknown file in a folder": ("digests/aliases.csv", "Osric Larkfield\n"),
    "a picture in a record": ("osric.png", b"\x89PNG\x00"),
    "facts held back that do not parse": ("facts-held.yaml", "x: ["),
    "facts held back that are no facts": ("facts-held.yaml", "- x\n"),
    "facts held back with a key twice": ("facts-held.yaml", "schema: acquaint/facts/v1\nfacts: {}\nfacts: {}\n"),
}  # fmt: skip


@pytest.mark.parametrize("reason", REASONS)
def test_whatever_refuses_a_caller_is_an_error_in_lint_that_names_the_file(config, tmp_path, put, reason):  # noqa: F811
    name, text = REASONS[reason]
    store = _on_disk(tmp_path, put, {})
    assert run("who", "ada-lovelace")[0] == 0
    path = tmp_path / "data/people/ol" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    code, out, err = run("who", "ada-lovelace")
    assert (code, out) == (1, "") and "acquaint lint" in err and "ol" not in err.split("acquaint lint")[0].split()
    assert name in {f["file"] for f in lint_store(store)["errors"] if f["entity"] == "people/ol"}
    code, out, _ = run("lint", caller=None)
    assert code == 1 and name in out


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs a file its owner may not open")
@pytest.mark.parametrize("name", ["sources.md", "PROFILE.md", "log/2026-09.md"])
def test_a_file_that_may_not_be_opened_refuses_and_is_named_by_lint(config, tmp_path, put, name):  # noqa: F811
    store = _on_disk(tmp_path, put, {"sources.md": "x", "log/2026-09.md": "x"})
    (tmp_path / "data/people/ol" / name).chmod(0)
    code, out, err = run("who", "ada-lovelace")
    assert (code, out) == (1, "") and "acquaint lint" in err and str(tmp_path) not in err
    [found] = [f for f in lint_store(store)["errors"] if f["entity"] == "people/ol"]
    assert found["message"].startswith(f"{name} could not be checked")


def test_a_linked_folder_in_a_record_refuses_and_is_linted(config, tmp_path, put):  # noqa: F811
    store = _on_disk(tmp_path, put, {})
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere/x.md").write_text("# Osric Larkfield\n", encoding="utf-8")
    try:
        (tmp_path / "data/people/ol/digests").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    assert run("who", "ada-lovelace")[:2] == (1, "")
    assert "people/ol/digests" in {f["file"] for f in lint_store(store)["errors"]}


def test_lint_reports_a_file_that_cannot_be_read_once(tmp_path, put):
    for name in ("identities.yaml", "asks.yaml", "facts.yaml", "digests/x.md", "sources.md"):
        store = _on_disk(tmp_path, put, {name: BAD_MD if name.endswith(".md") else "x: ["})
        assert len([f for f in lint_store(store)["errors"] if f["file"] == name]) == 1, name


def test_the_files_searched_for_names_are_the_files_that_are_checked(put, monkeypatch):
    """One function lists them for both: a file added there is read by both, and one that is not is read by neither."""
    lint = sys.modules["acquaint.lint"]  # `acquaint.lint` is the tool of that name
    store = _store(put, {"research/zzz.md": "# Osric Larkfield\n"}, "Larkfield")
    assert "called" in _body(store)
    plain = lint.files_with_names
    for module in (lint, callers):
        monkeypatch.setattr(module, "files_with_names", lambda e: [*plain(e), *(n for n in e if n == "research/zzz.md")])
    assert "called" not in _body(store)
    broken = _store(put, {"research/zzz.md": BAD_MD}, "x")
    assert "research/zzz.md" in {f["file"] for f in lint_store(broken)["errors"]}
    with pytest.raises(callers.CallerError):
        _body(broken)


# -------------------------------------------- 2. each caller has its own room for notes


def _notes(store, n, *, by, today="2026-09-02"):
    for i in range(n):
        append_observation(store, "ada-lovelace", f"note {i}", source="x", via=f"caller:{by}", today=today)


def test_one_caller_cannot_use_up_the_notes_of_another(config, tmp_path, put):  # noqa: F811
    config(TWO)
    store = _on_disk(tmp_path, put)
    _notes(store, LIMITS["unreviewed_notes"], by=GUEST)
    assert run("remember", "ada-lovelace", "likes tea")[0] == 1
    assert run("remember", "ada-lovelace", "likes tea", caller="second-guest")[0] == 0


def test_all_callers_together_have_a_limit_too(config, tmp_path, put):  # noqa: F811
    config(TWO)
    store = _on_disk(tmp_path, put)
    assert LIMITS["unreviewed_notes_in_all"] > 2 * LIMITS["unreviewed_notes"]
    for i in range(LIMITS["unreviewed_notes_in_all"] - 1):
        _notes(store, 1, by=f"other-{i}")
    assert run("remember", "ada-lovelace", "likes tea")[0] == 0
    code, out, err = run("remember", "ada-lovelace", "likes tea", caller="second-guest")
    assert (code, out) == (1, "") and "review" in err


# ----------------------------------------------------- 3. a name is not a handle

def _ids(*rows) -> dict:
    return {"identities.yaml": dump_yaml({"identities": [dict(row) for row in rows]})}


NAMES_NOT_HANDLES = {
    "former_name": ({"meta": {"former_name": "Eric House"}}, "met House there"),
    "nickname": ({"meta": {"nickname": "House"}}, "met House there"),
    "display_name": ({"meta": {"display_name": "Dev Main"}}, "saw Dev there"),
    "a field nobody knows": ({"meta": {"stage": "Labs"}}, "Labs sang"),
    "former_name, a page": ({"meta": {"former_name": "Zoe Page"}}, "the Page account"),
    "an identity with a space": (_ids({"platform": "whatsapp", "value": "Zoe Page"}), "Page"),
    "another identity with a space": (_ids({"platform": "slack", "value": "Dev Main"}), "Main"),
    "an identity that is a name": (_ids({"platform": "display_name", "value": "House"}), "House"),
    "a display name beside a handle": (_ids({"platform": "slack", "value": "U123", "display_name": "House"}), "House"),
    "a prefixed name": (_ids({"platform": "slack", "value": "slack:Eric House"}), "House"),
    "an address with its name": (_ids({"platform": "email", "value": "Eric House <x1@example.org>"}), "House"),
    "a name as a key": ({"meta": {"known_as": {"wintermute": "at work"}}}, "wintermute"),
    "a name as a key, in a list": ({"meta": {"known_as": [{"wintermute": "at work"}]}}, "Wintermute"),
    "a name as a key, two down": ({"meta": {"known_as": {"at_work": {"wintermute": None}}}}, "wintermute"),
    "a name as a key, in an identity": (_ids({"platform": "x", "value": "q1", "known_as": {"wintermute": "x"}}), "wintermute"),
    "a tag of an address": (_ids({"platform": "email", "value": "tb+wintermute@example.org"}), "wintermute"),
    "a query": (_ids({"platform": "web", "value": "https://example.org/u?name=wintermute&id=1"}), "wintermute"),
    "a query, escaped": (_ids({"platform": "web", "value": "https://example.org/u?to=https%3A%2F%2Fexample.net%2Fwintermute"}), "wintermute"),
    "a long link in a fact": ({"facts.yaml": dump_yaml({"schema": "acquaint/facts@1", "facts": {"links.main": {"value": "https://example.org/a/b/c/d/e/f/g/wintermute", "label": "amber", "source": "operator", "recorded": "2026-01-01"}}})}, "wintermute"),
    "a bare query": (_ids({"platform": "web", "value": "https://example.org/?wintermute"}), "wintermute"),
    "a fragment": ({"sources.md": "- https://example.org/talks#wintermute\n"}, "wintermute"),
    "a query in a link": ({"meta": {"website": "https://example.org/?q=winter-mute"}}, "wintermute"),
}  # fmt: skip


@pytest.mark.parametrize("place", NAMES_NOT_HANDLES)
def test_a_name_is_never_taken_for_a_handle(put, place):
    hidden, line = NAMES_NOT_HANDLES[place]
    body = _body(_store(put, json.loads(json.dumps(hidden)), line))
    assert "called" not in body and "it is fine" in body


def test_a_fact_that_maps_names_is_read_by_its_keys(put):
    facts = {"schema": "acquaint/facts@1", "facts": {"otherNames": {"value": {"wintermute": "at work"}, "label": "amber", "source": "operator", "recorded": "2026-01-01"}}}
    assert "called" not in _body(_store(put, {"facts.yaml": dump_yaml(facts)}, "wintermute"))


@pytest.mark.parametrize(
    "row, line",
    [
        ({"platform": "slack", "value": "ol_dev"}, "The dev team"),
        ({"platform": "email", "value": "house.ol@example.org"}, "The house plan"),
        ({"platform": "web", "value": "https://example.org/ol?utm_source=news&page=2#about"}, "The news page about the source"),
        ({"platform": "web", "value": "https://ol-labs.example.net/"}, "The labs"),
    ],
)
def test_the_common_words_of_a_handle_still_name_nobody(put, row, line):
    assert "called" in _body(_store(put, _ids(row), line))


def test_a_name_somewhere_keeps_its_strictness_beside_a_handle():
    """A form that must be found in any case is, even if another place would ask for a capital."""
    names = Names(parts=["Bo Larkfield"], loose=["bo"], handles=["bo_x"], titles=["Open Bo"])
    assert names.found_in("ask bo about it")


def test_no_field_of_the_package_is_taken_for_a_name_used_as_a_key(put):
    """The keys the package itself writes, nested, hide nothing."""
    known = policy_words("name_keys") | policy_words("record_keys") | policy_words("generic_keys")
    assert {k for k in _fields_in_the_source() if "." not in k} <= known
    nested = {"meta": {"zzz": {key: {"value": None} for key in known}}}
    assert "called" in _body(_store(put, nested, " ".join(sorted(known - {"aka"}))))


# ------------------------------------------ 4. plain English words of an org's title

TITLES = [("projects/first-principles", "First Principles"), ("orgs/osf", "Open Science Forum"), ("projects/annual-report", "Annual Report")]
FREE = ["the first day", "an open question about science", "sent a report", "open science is a good idea", "the forum", "on principle"]
KEPT = ["Open Science Forum", "met First Principles", "first principles", "the Principles launch", "the annual report", "the Forum", "OpenScience", "SCIENCE"]


@pytest.mark.parametrize("line", FREE)
def test_a_common_word_of_a_title_hides_only_with_a_capital(put, line):
    extra = {key: {"name": name} for key, name in TITLES}
    assert "called" in _body(_store(put, {}, line, extra=extra))


@pytest.mark.parametrize("line", KEPT)
def test_a_title_itself_is_hidden_in_any_case(put, line):
    extra = {key: {"name": name} for key, name in TITLES}
    assert "called" not in _body(_store(put, {}, line, extra=extra))


def test_a_person_of_that_name_stays_as_strict(put):
    extra = {"projects/first-principles": {"name": "First Principles"}, "people/ann": {"name": "Ann First"}}
    assert "called" not in _body(_store(put, {}, "the first day", extra=extra))
    assert "called" not in _body(_store(put, {}, "the open day", extra={"people/ann": {"name": "Ann Open"}}))


def test_an_uncommon_word_of_a_title_and_a_title_of_one_word_count_in_any_case(put):
    extra = {"projects/open-quill": {"name": "Open Quill"}, "projects/report": {"name": "Report"}}
    for line in ("the quill launch", "sent a report"):
        assert "called" not in _body(_store(put, {}, line, extra=extra)), line


def test_a_person_named_in_an_org_record_stays_as_strict(put):
    extra = {"orgs/osf": {"name": "Open Science Forum", "contact": "Ann First"}}
    assert "called" not in _body(_store(put, {}, "the first day", extra=extra))


def test_lint_lists_the_words_that_would_hide_most(config, tmp_path, put):  # noqa: F811
    store = _on_disk(tmp_path, put)
    put(store, "people/ann-field", meta={"name": "Ann Field"}, body="- x\n")
    put(store, "people/bo-stone", meta={"name": "Bo Stone"}, body="## Who\n" + "- in the field again\n" * 9)
    code, out, _ = run("--json", "lint", caller=None)
    found = json.loads(out)
    assert code == 0 and found["information"][0]["lines"] == 9 and found["information"][0]["word"] == "field"
    assert found["information"][0]["records"] == ["people/ann-field"]
    assert "field" in run("lint", caller=None)[1]
    config().unlink()
    assert json.loads(run("--json", "lint", caller=None)[1])["information"] == [], "no callers, nothing to say"


# ------------------------------------------- 5. a store that changes while it is read


def _change_during(monkeypatch, tmp_path, times, change):
    """Run ``change`` in the middle of the first ``times`` readings of the store."""
    import acquaint.store as store_module

    done = []
    plain = store_module.text_files

    def watched(root):
        files = plain(root)

        class Watched(type(files)):
            def __getitem__(self, key):
                text = super().__getitem__(key)
                if key == "people/ada-lovelace/PROFILE.md" and len(done) < times:
                    done.append(key)
                    change(len(done))
                return text

        files.__class__ = Watched
        return files

    monkeypatch.setattr(store_module, "text_files", watched)
    return done


def _new_record(root):
    def change(n):
        folder = root / f"people/a{n}"
        folder.mkdir()
        (folder / "PROFILE.md").write_text("---\nname: Osric Larkfield\n---\n", encoding="utf-8")

    return change


def _rename(root):
    def change(n):
        (root / "people/ol/PROFILE.md").write_text(f"---\nname: Bram Tarn{n}\n---\n", encoding="utf-8")

    return change


def _log_in_a_linked_folder(root):
    def change(n):
        (root / "people/ol/log").mkdir(exist_ok=True)
        (root / f"people/ol/log/2026-0{n}.md").write_text("x", encoding="utf-8")

    return change


@pytest.mark.parametrize("make", [_new_record, _rename, _log_in_a_linked_folder])
def test_a_store_that_changes_while_it_is_read_is_read_again_or_refused(tmp_path, put, monkeypatch, make):
    store = _on_disk(tmp_path, put, {})
    done = _change_during(monkeypatch, tmp_path, 1, make(tmp_path / "data"))
    copied = Store(store.root).snapshot()
    assert done and "people/a1" in copied or "Tarn1" in copied["people/ol"].name or "log/2026-01.md" in copied["people/ol"]
    monkeypatch.undo()
    _change_during(monkeypatch, tmp_path, 9, make(tmp_path / "data2"))
    _on_disk(tmp_path / "x", put, {})
    (tmp_path / "x/data").rename(tmp_path / "data2")
    with pytest.raises(AcquaintError, match="changed"):
        Store(tmp_path / "data2").snapshot()


def test_a_caller_is_refused_while_the_store_keeps_changing(config, tmp_path, put, monkeypatch):  # noqa: F811
    _on_disk(tmp_path, put, {})
    _change_during(monkeypatch, tmp_path, 9, _new_record(tmp_path / "data"))
    code, out, err = run("who", "ada-lovelace")
    assert (code, out) == (1, "") and "changed" in err and "arkfield" not in err


# --------------------------------------------------- 6. notes written at the same time



def _environment():
    return {**os.environ, "PYTHONPATH": str(Path(acquaint.__file__).parent.parent)}


def test_notes_written_at_the_same_time_are_all_kept_and_counted(config, tmp_path, put):  # noqa: F811
    store = _on_disk(tmp_path, put)
    most = LIMITS["unreviewed_notes"]
    _notes(store, most - 4, by=GUEST)
    command = [sys.executable, "-m", "acquaint"]
    callers_ = [[*command, "--caller", GUEST, "remember", "ada-lovelace", "likes tea"]] * 9
    own = [[*command, "remember", "ada-lovelace", "the operator saw it", "--source", "operator"]] * 5
    running = [subprocess.Popen(c, env=_environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE) for pair in zip(callers_, own + own) for c in pair]
    done = [p.wait() for p in running if p.communicate() is not None]
    assert done.count(0) == 4 + 9 and done.count(1) == 5
    entity = store["people/ada-lovelace"]
    entries = [(n, e) for n in entity if n.startswith("log/") for e in parse_log(entity[n])]
    ids = [(n, e["id"]) for n, e in entries]
    assert len(set(ids)) == len(ids) == most + 9
    assert sum(e.get("via") == f"caller:{GUEST}" for _, e in entries) == most


def test_threads_of_one_process_wait_for_each_other(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada"})
    work = [threading.Thread(target=_notes, args=(store, 5), kwargs={"by": f"c{i}"}) for i in range(6)]
    [t.start() for t in work]
    [t.join() for t in work]
    entries = parse_log(store["people/ada-lovelace"]["log/2026-09.md"])
    assert len(entries) == len({e["id"] for e in entries}) == 30


def test_a_writer_that_died_leaves_nothing_locked(config, tmp_path, put):  # noqa: F811
    store = _on_disk(tmp_path, put)
    dies = "import os\nfrom acquaint.edit import log_lock\nfrom acquaint.store import Store\nwith log_lock(Store()['people/ada-lovelace']):\n    print('held', flush=True)\n    os._exit(9)\n"
    done = subprocess.run([sys.executable, "-c", dies], env=_environment(), capture_output=True, text=True)
    assert (done.returncode, done.stdout.strip()) == (9, "held")
    assert run("remember", "ada-lovelace", "likes tea")[0] == 0
    assert run("who", "ada-lovelace")[0] == 0 and not lint_store(store)["errors"], "the lock file is nobody's record"


def test_a_note_waits_no_longer_than_the_lock_allows(config, tmp_path, put, monkeypatch):  # noqa: F811
    from acquaint import edit

    store = _on_disk(tmp_path, put)
    monkeypatch.setattr(edit, "LOG_LOCK_TIMEOUT", 0.05)
    with edit.log_lock(store["people/ada-lovelace"]):
        code, out, err = run("remember", "ada-lovelace", "likes tea")
    assert (code, out) == (1, "") and str(tmp_path) not in err


# ------------------------------------------------------ 7. notes already gone through


@pytest.mark.parametrize("through, shown", [("log/2026-09.md#e02", 1), ("log/2026-09.md#e03", 0), ("log/2026-08.md#e09", 3), ("log/2026-10.md#e01", 0), ("zzz", 3), (None, 3)])
def test_a_brief_shows_only_the_notes_nobody_went_through(store, put, through, shown):
    put(store, "people/ada-lovelace", meta={"name": "Ada", "consolidated_through": through})
    _notes(store, 3, by="bot")
    brief = compose_brief(store, "people/ada-lovelace", today="2026-09-03")
    notes = brief["caller_notes"]
    assert len(notes["shown"]) + notes["more"] == shown
    assert ("Notes from outside callers" in brief["text"]) == bool(shown)
    assert "note 0" not in brief["text"] or shown == 3


def test_what_was_gone_through_is_read_strictly_by_the_cap_too(config, tmp_path, put):  # noqa: F811
    store = _on_disk(tmp_path, put)
    _notes(store, LIMITS["unreviewed_notes"], by=GUEST)
    store["people/ada-lovelace"]["PROFILE.md"] = join_frontmatter({"name": "Ada Lovelace", "consolidated_through": "zzz"}, "")
    assert run("remember", "ada-lovelace", "likes tea")[0] == 1
