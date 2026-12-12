"""``install-skills``: links the shipped skills and agents into an agent host, dry run first."""

from __future__ import annotations

from pathlib import Path

from acquaint import tools
from acquaint.mcp import refs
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


def test_a_link_into_an_old_install_or_to_nothing_is_repointed_but_a_users_own_link_is_not(
    tmp_path,
):
    skills, _ = _shipped()
    old, mine, gone = skills[0], skills[1], skills[2]
    (tmp_path / "skills").mkdir()
    # an older install of this package (same data/skills/<name> tail), then the user's own copy
    # elsewhere, then a link to nothing
    stale_home = tmp_path / "old" / "acquaint" / "data" / "skills" / old
    stale_home.mkdir(parents=True)
    (tmp_path / "skills" / old).symlink_to(stale_home)
    own = tmp_path / "my-skills" / mine
    own.mkdir(parents=True)
    (tmp_path / "skills" / mine).symlink_to(own)
    (tmp_path / "skills" / gone).symlink_to(tmp_path / "nowhere")
    states = {
        a["name"]: a["state"]
        for a in tools.install_skills(target=str(tmp_path))["skills"]
        if a["kind"] == "skills"
    }
    assert (states[old], states[mine], states[gone]) == ("stale", "exists", "stale")
    tools.install_skills(target=str(tmp_path), write=True)
    shipped = Path(str(data_path("skills")))
    assert (tmp_path / "skills" / old).resolve() == (shipped / old).resolve()
    assert (tmp_path / "skills" / gone).resolve() == (shipped / gone).resolve()
    assert (
        tmp_path / "skills" / mine
    ).resolve() == own.resolve()  # the user's link stays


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
