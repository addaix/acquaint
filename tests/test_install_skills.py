"""``install-skills``: links the shipped skills and agents into an agent host, dry run first."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from acquaint import tools
from acquaint.resources import data_path


def _shipped():
    base = Path(str(data_path("skills"))).parent
    skills = sorted(p.parent.name for p in (base / "skills").glob("*/SKILL.md"))
    agents = sorted(p.name for p in (base / "agents").glob("*.md"))
    return skills, agents


def test_a_dry_run_lists_everything_and_changes_nothing(tmp_path):
    result = tools.install_skills(target=str(tmp_path))
    skills, agents = _shipped()
    assert result["dry_run"] and result["ok"] and skills and agents
    assert {a["name"] for a in result["skills"] if a["kind"] == "skills"} == set(skills)
    assert {a["name"] for a in result["skills"] if a["kind"] == "agents"} == set(agents)
    assert {a["state"] for a in result["skills"]} == {"new"}
    assert not any(tmp_path.iterdir())
    assert "--write" in result["text"]


def test_write_links_them_and_a_second_run_finds_them_current(tmp_path):
    tools.install_skills(target=str(tmp_path), write=True)
    skills, agents = _shipped()
    for name in skills:
        link = tmp_path / "skills" / name
        assert link.is_symlink() and (link / "SKILL.md").is_file()
    assert all((tmp_path / "agents" / a).is_symlink() for a in agents)
    again = tools.install_skills(target=str(tmp_path), write=True)
    assert {a["state"] for a in again["skills"]} == {"current"}


def test_a_folder_of_the_same_name_is_left_alone(tmp_path):
    mine = tmp_path / "skills" / "deslop"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("mine")
    result = tools.install_skills(target=str(tmp_path), write=True)
    states = {a["name"]: a["state"] for a in result["skills"]}
    assert states["deslop"] == "exists" and not mine.is_symlink()
    assert (mine / "SKILL.md").read_text() == "mine"


def test_only_a_dangling_link_into_an_old_install_is_repointed(tmp_path):
    skills, _ = _shipped()
    old, other, dev, mine, gone, loop = skills[:6]
    (tmp_path / "skills").mkdir()
    link = lambda name: tmp_path / "skills" / name  # noqa: E731
    # an older install that has since been removed: dangling, with this package's data tail
    link(old).symlink_to(tmp_path / "old" / "acquaint" / "data" / "skills" / old)
    # live links that are not ours: another package's skill of the same name, a development
    # checkout of this package, the user's own copy
    other_home = tmp_path / "otherpkg" / "data" / "skills" / other
    dev_home = tmp_path / "checkout" / "acquaint" / "data" / "skills" / dev
    mine_home = tmp_path / "my-skills" / mine
    for name, home in ((other, other_home), (dev, dev_home), (mine, mine_home)):
        home.mkdir(parents=True)
        link(name).symlink_to(home)
    link(gone).symlink_to(tmp_path / "unmounted" / "x")  # the user's, dangling
    link(loop).symlink_to(link(loop))  # a loop
    states = {
        a["name"]: a["state"]
        for a in tools.install_skills(target=str(tmp_path))["skills"]
        if a["kind"] == "skills"
    }
    assert states[old] == "stale"
    assert {states[n] for n in (other, dev, mine, gone, loop)} == {"exists"}
    tools.install_skills(target=str(tmp_path), write=True)
    shipped = Path(str(data_path("skills")))
    assert link(old).resolve() == (shipped / old).resolve()
    for name, home in ((other, other_home), (dev, dev_home), (mine, mine_home)):
        assert (
            link(name).resolve() == home.resolve()
        )  # untouched, not repointed to the shipped one
    assert link(gone).readlink().name == "x" and not link(gone).exists()
    assert link(loop).is_symlink() and link(loop).readlink().name == loop
    assert not list((tmp_path / "skills").glob(".*.tmp"))


def test_a_target_that_cannot_hold_links_is_an_error_on_its_rows_not_a_traceback(
    tmp_path,
):
    target = tmp_path / "file"
    target.write_text("not a folder")
    result = tools.install_skills(target=str(target), write=True)
    assert result["ok"] is False
    assert all(a["state"].startswith("error") for a in result["skills"])
    assert (
        tools.install_skills(target=str(target))["ok"] is False
    )  # a dry run says so too
    folder = tmp_path / "host"
    folder.mkdir()
    (folder / "skills").write_text("a file where the folder should be")
    result = tools.install_skills(target=str(folder))
    states = {a["kind"]: a["state"] for a in result["skills"]}
    assert states["skills"].startswith("error") and states["agents"] == "new"
    assert result["ok"] is False and "error" in result["summary"]


def test_write_rows_say_what_was_done(tmp_path):
    skills, _ = _shipped()
    (tmp_path / "skills").mkdir()
    old = tmp_path / "skills" / skills[0]
    old.symlink_to(tmp_path / "gone" / "acquaint" / "data" / "skills" / skills[0])
    states = {
        a["name"]: a["state"]
        for a in tools.install_skills(target=str(tmp_path), write=True)["skills"]
    }
    assert states[skills[0]] == "repointed" and states[skills[1]] == "linked"


def test_an_exists_row_says_when_it_is_a_copy_or_another_install(tmp_path):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    same, differs, other = skills[:3]
    (tmp_path / "skills").mkdir()
    copy = tmp_path / "skills" / same
    copy.mkdir()
    (copy / "SKILL.md").write_bytes((shipped / same / "SKILL.md").read_bytes())
    mine = tmp_path / "skills" / differs
    mine.mkdir()
    shipped_md = (shipped / differs / "SKILL.md").read_bytes()
    (mine / "SKILL.md").write_bytes(bytes([shipped_md[0] ^ 1]) + shipped_md[1:])  # same size
    other_install = tmp_path / "venv" / "acquaint" / "data" / "skills" / other
    other_install.mkdir(parents=True)
    (tmp_path / "skills" / other).symlink_to(other_install)
    result = tools.install_skills(target=str(tmp_path), write=True)
    rows = {a["name"]: a for a in result["skills"]}
    assert {rows[n]["state"] for n in (same, differs, other)} == {"exists"}
    assert "matches" in rows[same]["detail"] or "identical" in rows[same]["detail"]
    assert "differs" in rows[differs]["detail"]
    assert "another acquaint install or checkout" in rows[other]["detail"]
    assert result["ok"] and "a copy" in result["text"]
    assert not copy.is_symlink() and (mine / "SKILL.md").read_bytes() != shipped_md


def test_a_link_to_something_no_longer_shipped_is_reported_not_removed(tmp_path):
    (tmp_path / "skills").mkdir()
    (tmp_path / "agents").mkdir()
    gone = tmp_path / "skills" / "retired-skill"
    gone.symlink_to(tmp_path / "old" / "acquaint" / "data" / "skills" / "retired-skill")
    users = tmp_path / "skills" / "my-own"
    users.symlink_to(tmp_path / "elsewhere" / "my-own")
    renamed = tmp_path / "skills" / "renamed"  # a name of its own: the user's, not an orphan
    renamed.symlink_to(tmp_path / "old" / "acquaint" / "data" / "skills" / "retired-two")
    result = tools.install_skills(target=str(tmp_path), write=True)
    orphans = [a for a in result["skills"] if a["state"] == "orphan"]
    assert [a["name"] for a in orphans] == ["retired-skill"]
    assert "remove the dangling link" in orphans[0]["detail"]
    assert result["ok"] and gone.is_symlink() and users.is_symlink() and renamed.is_symlink()


def test_a_live_link_to_an_unshipped_skill_is_left_alone_not_called_dead(tmp_path):
    dev = tmp_path / "checkout" / "acquaint" / "data" / "skills" / "next-skill"
    dev.mkdir(parents=True)
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "next-skill").symlink_to(dev)
    (row,) = [
        a
        for a in tools.install_skills(target=str(tmp_path))["skills"]
        if a["state"] == "orphan"
    ]
    assert "left alone" in row["detail"]


def test_the_default_host_follows_claude_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "second-account"))
    assert tools.install_skills()["target"] == str(tmp_path / "second-account")


def test_an_empty_target_is_an_error_not_the_real_home(tmp_path, monkeypatch):
    # isolated: were the guard to go, the links must land here, not in a real ~/.claude
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "host"))
    monkeypatch.chdir(tmp_path)  # a blank path would be the current folder
    for empty in ("", "   "):
        with pytest.raises(tools.AcquaintError, match="empty"):
            tools.install_skills(target=empty, write=True)
    assert not any(tmp_path.iterdir())


def test_a_throwaway_install_refuses_write_and_warns_on_a_dry_run(tmp_path, monkeypatch):


    monkeypatch.setattr(tools, "_ephemeral", lambda base: True)
    assert "throwaway" in tools.install_skills(target=str(tmp_path))["text"]
    with pytest.raises(tools.AcquaintError, match="uv tool install"):
        tools.install_skills(target=str(tmp_path), write=True)
    assert not any(tmp_path.iterdir())


def test_cache_paths_are_throwaway_and_a_tool_install_is_not(tmp_path):
    uvx = tmp_path / ".cache" / "uv" / "archive-v0" / "abc" / "acquaint" / "data"
    pipx = tmp_path / ".local" / "pipx" / ".cache" / "abc" / "acquaint" / "data"
    tool = tmp_path / ".local" / "share" / "uv" / "tools" / "acquaint" / "data"
    mac = tmp_path / "Library" / "Caches" / "pipx" / "abc" / "acquaint" / "data"
    linux = tmp_path / ".cache" / "pipx" / "abc" / "acquaint" / "data"
    win = tmp_path / "AppData" / "Local" / "pipx" / "pipx" / "Cache" / "abc" / "acquaint"
    assert all(tools._ephemeral(p) for p in (uvx, pipx, mac, linux, win))
    scattered = tmp_path / "home" / "pipx" / "work" / ".cache" / "venvs" / "acquaint"
    assert not tools._ephemeral(scattered)
    assert not tools._ephemeral(tool)


def test_removal_is_suggested_only_for_a_whole_identical_copy(tmp_path):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    name = skills[0]
    (tmp_path / "skills").mkdir()
    copy = tmp_path / "skills" / name
    copy.mkdir()
    (copy / "SKILL.md").write_bytes((shipped / name / "SKILL.md").read_bytes())
    (copy / "my-notes.md").write_text("mine")
    (row,) = [
        a for a in tools.install_skills(target=str(tmp_path))["skills"] if a["name"] == name
    ]
    assert "other files differ" in row["detail"] and "remove it to link" not in row["detail"]


def test_a_dangling_link_named_like_ours_gets_no_removal_advice(tmp_path):
    skills, _ = _shipped()
    (tmp_path / "skills").mkdir()
    # a loop whose target path ends in acquaint/data/skills/<name>: not another install
    loop_home = tmp_path / "x" / "acquaint" / "data" / "skills" / skills[1]
    loop_home.parent.mkdir(parents=True)
    loop_home.symlink_to(loop_home)
    (tmp_path / "skills" / skills[1]).symlink_to(loop_home)
    rows = {
        a["name"]: a for a in tools.install_skills(target=str(tmp_path))["skills"]
    }
    assert "detail" not in rows[skills[1]]


# --- #126: the review leftovers of #125 ------------------------------------------------------


def test_a_host_whose_skills_folder_is_the_shipped_one_is_current_and_never_told_to_remove_it(tmp_path):
    base = Path(str(data_path("skills"))).parent
    (tmp_path / "skills").symlink_to(base / "skills", target_is_directory=True)
    result = tools.install_skills(target=str(tmp_path))
    rows = [a for a in result["skills"] if a["kind"] == "skills"]
    assert rows and {a["state"] for a in rows} == {"current"}
    assert not any("remove" in a.get("detail", "") for a in rows)
    at_data = tools.install_skills(target=str(base))
    assert {a["state"] for a in at_data["skills"]} == {"current"}


def test_a_copy_with_something_the_walk_cannot_compare_is_not_identical(tmp_path):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills"))) / skills[0]
    copy = tmp_path / "copy"
    import shutil

    shutil.copytree(shipped, copy)
    assert tools._same_tree(copy, shipped)
    (copy / "notes").symlink_to(tmp_path, target_is_directory=True)
    assert not tools._same_tree(copy, shipped)
    (copy / "notes").unlink()
    if hasattr(os, "mkfifo"):
        os.mkfifo(copy / "pipe")
        assert not tools._same_tree(copy, shipped)


def test_skill_md_is_compared_before_any_walk(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    for folder, text in ((a, "one"), (b, "two")):
        folder.mkdir()
        (folder / "SKILL.md").write_text(text)
    monkeypatch.setattr(os, "walk", lambda *args, **kw: pytest.fail("walked"))
    assert not tools._same_tree(a, b)


def test_a_dangling_and_an_unreadable_link_are_told_apart(tmp_path, monkeypatch):
    gone = tmp_path / "gone"
    gone.symlink_to(tmp_path / "nowhere")
    assert tools._target_state(gone) == "missing"
    here = tmp_path / "here"
    here.symlink_to(tmp_path)
    assert tools._target_state(here) == "present"

    def denied(path, *args, **kw):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(os, "stat", denied)
    assert tools._target_state(here) == "unreadable"


def test_could_not_look_for_orphans_is_a_warning(tmp_path, monkeypatch):
    def unlistable(host, shipped):
        raise PermissionError(13, "Permission denied", str(host / "skills"))

    monkeypatch.setattr(tools, "_orphans", unlistable)
    result = tools.install_skills(target=str(tmp_path))
    assert result["ok"] and "could not look for orphans" in result["text"]


def test_a_target_keeps_its_spaces(tmp_path):
    spaced = tmp_path / "host "
    result = tools.install_skills(target=str(spaced))
    assert all(a["link"].startswith(str(spaced) + os.sep) for a in result["skills"])


def test_a_skills_folder_linked_to_another_checkout_is_never_advised_for_removal(tmp_path):
    import shutil

    base = Path(str(data_path("skills"))).parent
    other = tmp_path / "other" / "acquaint" / "data"
    shutil.copytree(base / "skills", other / "skills")
    shutil.copytree(base / "agents", other / "agents")
    host = tmp_path / "host"
    host.mkdir()
    (host / "skills").symlink_to(other / "skills", target_is_directory=True)
    (host / "agents").symlink_to(other / "agents", target_is_directory=True)
    for target in (host, other):
        rows = tools.install_skills(target=str(target))["skills"]
        assert rows and {a["state"] for a in rows} == {"exists"}
        assert not any("remove" in a.get("detail", "") for a in rows)
        assert all("left alone" in a["detail"] for a in rows)


def test_an_unreadable_subfolder_or_a_file_gone_mid_walk_makes_a_copy_differ(tmp_path, monkeypatch):
    import shutil

    skills, _ = _shipped()
    shipped = Path(str(data_path("skills"))) / skills[0]
    copy = tmp_path / "copy"
    shutil.copytree(shipped, copy)
    (copy / "notes").mkdir()
    real_walk = os.walk

    def walk(top, onerror=None, **kw):
        for folder, subfolders, names in real_walk(top, onerror=onerror, **kw):
            if Path(folder) == copy / "notes":
                onerror(PermissionError(13, "Permission denied", folder))
                continue
            yield folder, subfolders, names

    monkeypatch.setattr(os, "walk", walk)
    assert not tools._same_tree(copy, shipped)
    monkeypatch.undo()
    (copy / "notes").rmdir()
    real_lstat = os.lstat

    def lstat(path, *args, **kw):
        if Path(path).name == "SKILL.md" and Path(path).parent == copy:
            raise FileNotFoundError(2, "gone", str(path))
        return real_lstat(path, *args, **kw)

    monkeypatch.setattr(os, "lstat", lstat)
    assert not tools._same_tree(copy, shipped)
    # a doubt, not a skipped name: the copy compared with itself is not called identical
    assert not tools._same_tree(copy, copy)


def test_an_orphan_link_this_user_cannot_read_is_left_alone_not_called_dangling(tmp_path, monkeypatch):
    (tmp_path / "skills").mkdir()
    orphan = tmp_path / "skills" / "retired-skill"
    orphan.symlink_to(tmp_path / "venv" / "acquaint" / "data" / "skills" / "retired-skill")
    real_stat = os.stat

    def stat(path, *args, **kw):
        if Path(path) == orphan and kw.get("follow_symlinks", True):  # lstat still works
            raise PermissionError(13, "Permission denied", str(path))
        return real_stat(path, *args, **kw)

    monkeypatch.setattr(os, "stat", stat)
    rows = {a["name"]: a for a in tools.install_skills(target=str(tmp_path))["skills"]}
    assert rows["retired-skill"]["state"] == "orphan"
    assert "cannot be read" in rows["retired-skill"]["detail"]


def test_a_copy_reached_through_a_linked_home_still_gets_its_advice(tmp_path):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    real_home = tmp_path / "data" / "home"
    copy = real_home / "skills" / skills[0]
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_bytes((shipped / skills[0] / "SKILL.md").read_bytes())
    (tmp_path / "home").symlink_to(real_home, target_is_directory=True)
    rows = {a["name"]: a for a in tools.install_skills(target=str(tmp_path / "home"))["skills"]}
    assert "left alone" not in rows[skills[0]]["detail"]
    assert "a copy" in rows[skills[0]]["detail"]


@pytest.mark.parametrize("mounted", ["skill", "skills", "host"])
def test_a_copy_in_a_mounted_folder_is_never_advised_for_removal(tmp_path, monkeypatch, mounted):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    host = tmp_path / "host"
    copy = host / "skills" / skills[0]
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_bytes((shipped / skills[0] / "SKILL.md").read_bytes())
    point = {"skill": copy, "skills": copy.parent, "host": host}[mounted]
    real_ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: Path(p) == point or real_ismount(p))
    rows = {a["name"]: a for a in tools.install_skills(target=str(host))["skills"]}
    assert "mounted folder" in rows[skills[0]]["detail"] and "remove" not in rows[skills[0]]["detail"]
    monkeypatch.setattr(os.path, "ismount", lambda p: Path(p) == tmp_path)  # above the host: not ours to judge
    rows = {a["name"]: a for a in tools.install_skills(target=str(host))["skills"]}
    assert "identical" in rows[skills[0]]["detail"]


def test_a_windows_link_loop_reads_as_missing_not_unreadable(tmp_path, monkeypatch):
    here = tmp_path / "loop"
    here.symlink_to(tmp_path)

    def loop(path, *args, **kw):
        error = OSError(22, "The name of the file cannot be resolved by the system", str(path))
        error.winerror = 1921
        raise error

    monkeypatch.setattr(os, "stat", loop)
    assert tools._target_state(here) == "missing"


# ------------------------------------------------------------------ the leftovers of #126 (#129)


def _other_checkout(tmp_path, package="acquaint", *, marks=True):
    import shutil

    base = Path(str(data_path("skills"))).parent
    data = tmp_path / "other" / package / "data"
    shutil.copytree(base / "skills", data / "skills")
    shutil.copytree(base / "agents", data / "agents")
    if marks:
        for mark in ("__init__.py", "tools.py", "store.py", "resources.py"):
            (data.parent / mark).write_text("", encoding="utf-8")
    return data


def test_write_never_adds_links_inside_another_installs_folder(tmp_path):
    from acquaint.store import AcquaintError

    data = _other_checkout(tmp_path)
    (data / "skills" / [n for n in sorted(os.listdir(data / "skills")) if n != "acquaint"][0]).rename(data / "skills" / "gone-for-the-test")
    host = tmp_path / "host"
    host.mkdir()
    (host / "skills").symlink_to(data / "skills", target_is_directory=True)
    assert any(a["state"] == "new" for a in tools.install_skills(target=str(host))["skills"])  # a dry run says so
    for target in (host, data):  # through a linked folder, or --target into the checkout itself
        with pytest.raises(AcquaintError, match="another acquaint install"):
            tools.install_skills(target=str(target), write=True)
    assert not any(p.is_symlink() for p in (data / "skills").iterdir())


def test_a_vendored_acquaint_under_another_name_is_known_by_its_modules(tmp_path, monkeypatch):
    skills, _ = _shipped()
    monkeypatch.setattr(os.path, "ismount", lambda p: False)  # wherever the test's temp folder is
    for marks, expected in ((True, "left alone"), (False, "identical")):
        data = _other_checkout(tmp_path / str(marks), "acq2", marks=marks)
        host = tmp_path / str(marks) / "host"
        host.mkdir()
        (host / "skills").symlink_to(data / "skills", target_is_directory=True)
        rows = {a["name"]: a for a in tools.install_skills(target=str(host))["skills"]}
        assert expected in rows[skills[0]]["detail"], rows[skills[0]]


def test_a_dotfiles_linked_host_keeps_its_advice_across_a_home_partition(tmp_path, monkeypatch):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    home = tmp_path / "home" / "ada"
    copy = home / "dotfiles" / "claude" / "skills" / skills[0]
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_bytes((shipped / skills[0] / "SKILL.md").read_bytes())
    host = home / ".claude"
    host.mkdir()
    (host / "skills").symlink_to(copy.parent, target_is_directory=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # what Path.home() reads on Windows
    partition = tmp_path / "home"
    real_ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: Path(p) == partition or real_ismount(p))
    rows = {a["name"]: a for a in tools.install_skills(target=str(host))["skills"]}
    assert "identical" in rows[skills[0]]["detail"]


def test_a_skills_folder_linked_to_a_mounted_volume_is_never_advised_for_removal(tmp_path, monkeypatch):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    volume = tmp_path / "volume"
    copy = volume / "skills" / skills[0]
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_bytes((shipped / skills[0] / "SKILL.md").read_bytes())
    host = tmp_path / "host"
    host.mkdir()
    (host / "skills").symlink_to(volume / "skills", target_is_directory=True)
    real_ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: Path(p) == volume or real_ismount(p))
    rows = {a["name"]: a for a in tools.install_skills(target=str(host))["skills"]}
    assert "mounted folder" in rows[skills[0]]["detail"] and "remove" not in rows[skills[0]]["detail"]


def test_the_shipped_tree_is_matched_without_case_where_the_file_system_ignores_it(monkeypatch):
    from acquaint.tools import _shipped_tree

    if os.path.normcase("A") == "A":  # a case-sensitive system (Windows folds case already)
        assert not _shipped_tree(Path("/opt/Acquaint/Data/Skills"), "skills")
    monkeypatch.setattr(os.path, "normcase", str.lower)  # what Windows does
    assert _shipped_tree(Path("/opt/Acquaint/Data/Skills"), "skills")


# ------------------------------------------------------------------ review round 1 of #129


def test_write_is_refused_anywhere_inside_another_install_and_the_dry_run_says_so(tmp_path):
    from acquaint.store import AcquaintError

    data = _other_checkout(tmp_path)
    for target in (data / "skills", data.parent, data):  # its skills folder, its package, its data
        dry = tools.install_skills(target=str(target))
        assert "--write is refused here" in dry["text"], target
        with pytest.raises(AcquaintError, match="inside another acquaint install"):
            tools.install_skills(target=str(target), write=True)
    assert not (data / "skills" / "skills").exists() and not (data.parent / "skills").exists()


def test_a_host_linked_to_this_installs_own_folders_can_write(tmp_path):
    base = Path(str(data_path("skills"))).parent
    host = tmp_path / "host"
    host.mkdir()
    (host / "skills").symlink_to(base / "skills", target_is_directory=True)
    done = tools.install_skills(target=str(host), write=True)
    assert done["ok"] and "refused" not in done["text"]
    assert not any(p.is_symlink() for p in (base / "skills").iterdir())  # nothing written into itself


def test_no_home_folder_is_no_crash(tmp_path, monkeypatch):
    skills, _ = _shipped()
    shipped = Path(str(data_path("skills")))
    copy = tmp_path / "host" / "skills" / skills[0]
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_bytes((shipped / skills[0] / "SKILL.md").read_bytes())

    def no_home():
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", staticmethod(no_home))
    assert tools.install_skills(target=str(tmp_path / "host"))["skills"]


def test_a_package_with_the_same_module_names_is_not_acquaint(tmp_path):
    from acquaint.tools import _is_acquaint_package

    other = tmp_path / "otherpkg"
    (other / "data" / "skills" / "their-skill").mkdir(parents=True)
    for mark in ("__init__.py", "tools.py", "store.py", "resources.py"):
        (other / mark).write_text("", encoding="utf-8")
    assert not _is_acquaint_package(other)


# ------------------------------------------------------------------ the leftovers of #129 (#132)


def test_a_host_linked_to_an_ordinary_folder_named_like_an_install_is_not_refused(tmp_path):
    ordinary = tmp_path / "notes" / "acquaint" / "data" / "skills"  # the name only, no install behind it
    ordinary.mkdir(parents=True)
    host = tmp_path / "host"
    host.mkdir()
    (host / "skills").symlink_to(ordinary, target_is_directory=True)
    dry = tools.install_skills(target=str(host))
    assert "--write is refused here" not in dry["text"]


def test_a_dangling_link_into_a_removed_install_says_it_dangles(tmp_path):
    import shutil

    from acquaint.store import AcquaintError

    data = _other_checkout(tmp_path)
    host = tmp_path / "host"
    host.mkdir()
    (host / "skills").symlink_to(data / "skills", target_is_directory=True)
    shutil.rmtree(data.parent)  # the install is gone: the link dangles
    with pytest.raises(AcquaintError, match="dangles"):
        tools.install_skills(target=str(host), write=True)


def test_no_target_and_no_home_is_an_acquaint_error_that_says_to_pass_target(monkeypatch):
    from acquaint.store import AcquaintError

    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)

    def no_home(self):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "expanduser", no_home)
    with pytest.raises(AcquaintError, match="--target"):
        tools.install_skills()
