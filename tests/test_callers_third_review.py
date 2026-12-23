"""Caller mode, the last review: files that are listed and not there, facts held back, kinds of record nobody foresaw, words glued in a domain, files nobody reads, the lock file.

Everybody here is invented.
"""

import inspect
import json
import subprocess

import pytest

from acquaint import tools
from acquaint.edit import append_observation, log_lock
from acquaint.lint import lint_store
from acquaint.records import dump_yaml
from acquaint.redact import Names
from acquaint.store import Store
from test_callers import config, run  # noqa: F401 - `config` is a fixture
from test_callers_review import _body, _store
from test_callers_second_review import _on_disk
from test_sync import REPO, FakeGh, _git, _pushed_files, github, gitconfig, scripted_gh  # noqa: F401 - fixtures

HELD = "facts-held.yaml"


def _held(*facts, **more) -> str:
    rows = {name: {"value": value, "label": "red", "source": "operator", "recorded": "2026-01-01", **more} for name, value in facts}
    return dump_yaml({"schema": "acquaint/facts/v1", "facts": rows})


# ----------------------------------------- 1. a listed file that is not there


@pytest.mark.parametrize("name", ["PROFILE.md", "identities.yaml", "sources.md", "aliases.txt", "digests"])
def test_a_link_to_nothing_refuses_and_is_linted(config, tmp_path, put, name):  # noqa: F811
    store = _on_disk(tmp_path, put, {})
    path = tmp_path / "data/people/ol" / name
    if path.exists():
        path.rename(tmp_path / "moved")
    try:
        path.symlink_to(tmp_path / "nowhere")
    except OSError:
        pytest.skip("no links here")
    code, out, err = run("who", "ada-lovelace")
    assert (code, out) == (1, "") and "acquaint lint" in err and str(tmp_path) not in err
    assert [f for f in lint_store(store)["errors"] if "ol" in f["entity"] + f["file"] and name in f["file"] + f["message"]]


def test_a_link_that_leads_somewhere_is_read(config, tmp_path, put):  # noqa: F811
    store = _on_disk(tmp_path, put, {})
    (tmp_path / "ids.yaml").write_text(dump_yaml({"identities": [{"platform": "x", "value": "wintermute", "source": "operator"}]}), encoding="utf-8")
    try:
        (tmp_path / "data/people/ol/identities.yaml").symlink_to(tmp_path / "ids.yaml")
    except OSError:
        pytest.skip("no links here")
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, body="## Who\n- met Wintermute\n- fine\n")
    code, out, _ = run("who", "ada-lovelace")
    assert code == 0 and "fine" in out and "Wintermute" not in out


# ------------------------------------------------------ 2. facts held back

CANARIES = ["Quillonby", "9 Marrowbone Yard", "zorvex-77"]
FACTS_HELD = _held(("name.former", CANARIES[0]), ("addresses.home", CANARIES[1]), ("notes.other", [CANARIES[2]]))


def test_a_name_held_back_is_a_name_to_hide(put):
    assert "called" not in _body(_store(put, {HELD: FACTS_HELD}, "quillonby"))
    assert "called" not in _body(_store(put, {HELD: FACTS_HELD}, "Zorvex"))
    assert "called" not in _body(_store(put, {}, "Quillonby", ada={HELD: FACTS_HELD})), "of the record itself too"


def test_a_value_held_back_is_never_a_fact_shown(put):
    """The same name in both files: the one in ``facts.yaml`` is shown, the other hides."""
    clear = _held(("name.former", "Bramble"), label="clear")
    from acquaint.callers import caller_view

    view = caller_view(_store(put, {}, "Quillonby", ada={"facts.yaml": clear, HELD: FACTS_HELD}), ["person:ada-lovelace"])
    files = "".join(view.store.files.values())
    assert "Bramble" in files and not any(c in files for c in CANARIES) and "called" not in files


def test_lint_accepts_facts_held_back(store, put):
    put(store, "people/ada-lovelace", meta={"name": "Ada"}, files={HELD: FACTS_HELD})
    assert not [f for f in lint_store(store)["errors"] + lint_store(store)["warnings"] if f["file"] == HELD]


BAD_HELD = {
    "does not parse": f"schema: acquaint/facts/v1\nfacts:\n  name.former: [{CANARIES[0]}\n  x: *{CANARIES[0]}",
    "an unknown tag": f"schema: acquaint/facts/v1\nfacts: {{name.former: !{CANARIES[0]} x}}\n",
    "a value that became a key": f"schema: acquaint/facts/v1\nfacts:\n  name.former: {{value: Ada, {CANARIES[0]}, label: red, source: operator, recorded: 2026-01-01}}\n",
    "a value twice, as a key": f"schema: acquaint/facts/v1\nfacts:\n  name.former: {{value: {{{CANARIES[0]}: 1, {CANARIES[0]}: 2}}, label: red, source: operator, recorded: 2026-01-01}}\n",
    "a source that is no source": _held(("name.former", CANARIES[0]), source="2026-01-01"),
    "a label nobody knows": _held(("name.former", CANARIES[0]), label=CANARIES[0]),
    "a date that is none": _held(("name.former", CANARIES[0]), recorded=CANARIES[0]),
    "due for review": _held(("name.former", CANARIES[0]), review_by="2001-02-03"),
    "a status nobody knows": _held(("name.former", CANARIES[0]), status=CANARIES[0]),
    "a list": f"- {CANARIES[0]}\n",
    "an unknown key at the top": f"schema: acquaint/facts/v1\n{CANARIES[0]}: 1\nfacts: {{}}\n",
    "an odd name": _held((f"{CANARIES[0]} {CANARIES[1]}", "x")),
    "bytes that are not UTF-8": f"schema: acquaint/facts/v1\nfacts: {{name.former: {CANARIES[0]}\ufffd}}\n",
}  # fmt: skip


@pytest.mark.parametrize("why", BAD_HELD)
def test_a_problem_with_facts_held_back_never_says_a_value(store, put, why):
    put(store, "people/ada-lovelace", meta={"name": "Ada"}, files={HELD: BAD_HELD[why]})
    found = lint_store(store)
    mine = [f for f in found["errors"] + found["warnings"] if f["file"] == HELD]
    assert mine and (why == "due for review" or [f for f in mine if f["severity"] == "error"])
    said = json.dumps(found, ensure_ascii=False)
    assert not any(c in said for c in CANARIES) and "2001" not in said


#: One value for each argument a tool may ask for.
ARGUMENTS = {
    **dict.fromkeys(("name", "person", "entity", "people", "handle"), "ada-lovelace"),
    **{"text": "met Ada Lovelace", "field": "name.former", "level": "known", "kind": "request", "to": "ada-king", "ref": "email:x1", "project": "loom"},
    **{"repo": REPO, "heading": "Takeaways", "rows": "- x [at: 2026-01-01]", "channel": "email", "checked": "2026-01-01T00:00:00Z", "ask": "x", "sender": "ada-lovelace"},
    **{"at": "2026-01-01T00:00:00Z", "asset_id": "portrait", "file": "x.png", "label": "clear", "source": "operator", "ask_id": "a1", "state": "answered"},
    **{"anchor": "email:x1", "phase": "done", "by": "ada-lovelace", "readers": ["ada-lovelace"], "claims": ["x"], "said_id": "s1", "note": "x"},
}  # fmt: skip
MORE = [{}, {"field": "name.former"}, {"field": "addresses.home"}, {"brief": True}, {"confirmed_by_operator": True, "purpose": "x"}, {"confirm": True}, {"dry_run": True}, {"kind": "person"}]


@pytest.mark.parametrize("tool", [t.__name__ for t in tools.TOOLS if t.__name__ != "install_skills"])
def test_no_verb_prints_a_fact_held_back(config, tmp_path, put, monkeypatch, tool):  # noqa: F811
    """Without a caller: whatever the verb answers, or says when it cannot."""

    def nothing_outside(*_, **__):
        raise OSError("no other program runs in this test")

    monkeypatch.setattr(subprocess, "run", nothing_outside)
    monkeypatch.setattr(subprocess, "Popen", nothing_outside)
    called = 0
    for held in (FACTS_HELD, BAD_HELD["does not parse"], BAD_HELD["a value that became a key"]):
        for i, more in enumerate(MORE):
            root = tmp_path / f"data{called}"
            store = Store(root)
            put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace", "operator": True}, body="## Who\n- x [source: operator]\n", files={HELD: held})
            put(store, "projects/loom", meta={"name": "Loom"}, files={HELD: held})
            function = getattr(tools, tool)
            asked = inspect.signature(function).parameters
            if i and not set(more) <= set(asked):
                continue
            given = {k: ARGUMENTS[k] for k, p in asked.items() if p.default is p.empty} | more | {"data_dir": str(root)}
            if given.get("people") and tool == "disclosure":
                given["people"] = ["ada-lovelace"]
            try:
                said = json.dumps(function(**given), ensure_ascii=False, default=str)
            except Exception as error:  # noqa: BLE001 - what it says is what is looked at
                said = f"{error!r} {error}"
            called += 1
            assert not any(c in said for c in CANARIES), (tool, more)
    assert called >= 3


@pytest.mark.parametrize("caller", [None, "guest"])
def test_the_command_line_prints_no_fact_held_back(config, tmp_path, put, caller):  # noqa: F811
    config('[callers.guest]\nrecords = ["person:ada-lovelace"]\n')
    put(Store(tmp_path / "data"), "people/ada-lovelace", meta={"name": "Ada Lovelace"}, files={HELD: FACTS_HELD})
    for argv in (["who", "ada-lovelace"], ["brief", "ada-lovelace"], ["who", "ada-lovelace", "--field", "name.former"], ["fact", "ada-lovelace", "name.former"], ["lint"]):
        for form in ([], ["--json"]):
            code, out, err = run(*form, *argv, caller=caller)
            assert out + err and not any(c in out + err for c in CANARIES), argv


# -------------------------------------------------- 3. records of another kind


@pytest.mark.parametrize("key, name, line", [("contacts/grant-young", "Grant Young", "the young one"), ("contacts/grant-young", "Grant Young", "a grant"), ("clients/van-ho", "Van Ho", "Ho"), ("clients/al-first", "Al First", "Al said"), ("clients/al-first", "Al First", "the first")])
def test_a_record_of_an_open_kind_is_as_strict_as_a_person(put, key, name, line):
    assert "called" not in _body(_store(put, {}, line, extra={key: {"name": name}}))


@pytest.mark.parametrize("folder", ["orgs", "projects", "groups"])
def test_the_capital_rule_is_for_orgs_projects_and_groups(put, folder):
    assert "called" in _body(_store(put, {}, "the young one", extra={f"{folder}/young-forum": {"name": "Young Forum"}}))


# ------------------------------------------- 4. words glued in an org's domain


def _site(put, line, *, key="orgs/fp", domain="firstprinciples.example"):
    return _body(_store(put, {}, line, extra={key: {"name": "FP", "website": f"https://www.{domain}/about"}}))


@pytest.mark.parametrize("domain", ["firstprinciples.example", "first-principles.example", "principles.example", "principlesfirst.example"])
def test_a_plain_word_in_an_orgs_domain_counts_with_a_capital(put, domain):
    assert "called" in _site(put, "on principles", domain=domain) and "called" not in _site(put, "Principles", domain=domain)


def test_the_domain_itself_and_its_other_words_count_in_any_case(put):
    for line in ("firstprinciples", "first principles", "firstprinciples.example"):
        assert "called" not in _site(put, line), line
    assert "called" not in _site(put, "the wintermute plan", domain="wintermutelabs.example")


def test_a_persons_domain_stays_as_strict(put):
    for key in ("people/fp", "contacts/fp"):
        assert "called" not in _site(put, "on principles", key=key)


def test_a_glued_word_that_somebody_is_called_counts_in_any_case():
    names = Names(title_handles=["firstprinciples"], handles=["annprinciples"])
    assert names.found_in("on principles") and not Names(title_handles=["firstprinciples"]).found_in("on principles")


# --------------------------------------------------- 5. files nobody reads


@pytest.mark.parametrize("name", ["assets/notes.txt", "assets/manifest.yaml", "research/names.json", "research/names.yaml", "log/notes.txt", "reads.jsonl", "refresh.toml", ".hidden.txt"])
def test_files_that_are_known_or_left_alone_refuse_nobody(config, tmp_path, put, name):  # noqa: F811
    store = _on_disk(tmp_path, put, {name: "assets: []\n" if name.endswith("yaml") else ""})
    assert run("who", "ada-lovelace")[0] == 0
    assert not [f for f in lint_store(store)["errors"] if f["rule"] == "unknown-file"]


# ------------------------------------------------------------ 6. the lock file


@pytest.mark.parametrize("ignored", [None, "# mine\n_index/\n", ""])
def test_the_lock_file_is_neither_synced_nor_linted(config, tmp_path, put, github, scripted_gh, ignored):  # noqa: F811
    from acquaint import sync

    store = _on_disk(tmp_path, put)
    root = tmp_path / "data"
    sync.init(root, repo=REPO, run=FakeGh())
    (root / ".gitignore").unlink()
    if ignored is not None:
        (root / ".gitignore").write_text(ignored, encoding="utf-8")
    append_observation(store, "ada-lovelace", "likes tea", source="operator")
    assert (root / "people/ada-lovelace/.log.lock").exists()
    with log_lock(store["people/ada-lovelace"]):
        assert not [f for f in lint_store(store)["errors"] + lint_store(store)["warnings"] if "lock" in f["file"]]
    for scope in ({"entities": ["people/ada-lovelace"]}, {"everything": True, "message": "all"}):
        sync.push(root, run=FakeGh(), **scope)
        append_observation(store, "ada-lovelace", "and coffee", source="operator")
    tracked = _git("ls-files", cwd=root).stdout
    assert "log/2" in tracked and "lock" not in tracked
