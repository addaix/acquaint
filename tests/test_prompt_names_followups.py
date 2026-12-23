"""Names the prompt hook missed or misread (#150). Everybody here is invented."""

import json

import pytest

from acquaint import tools
from acquaint.prompt_names import _frontmatter, entry_files, lines_for, names_in


def person(files, slug, name, aka=()):
    files[f"people/{slug}/PROFILE.md"] = f"---\nname: {name}\naka: {json.dumps(list(aka))}\n---\n\n## Who\n"


def said(files, prompt):
    return [line.split('"')[1] for line in lines_for(prompt, names_in(files))]


@pytest.mark.parametrize(
    ("name", "qualifier", "small", "alone", "whole"),
    [
        ("Anna Page", "Acme", "open the page", "ask Page", "ask Anna Page"),
        ("Dora O'Example", None, "an o'example", "ask O'Example", "ask Dora O'Example"),
        ("Dora O'Example", "Acme", "an o'example", "ask O'Example", "ask Dora O'Example"),
        ("Zoë Åtester", "Acme", "the atester", "ask Åtester", "ask Zoë Åtester"),
    ],
)
def test_a_former_name_is_known_by_an_id_that_only_starts_with_it(tmp_path, name, qualifier, small, alone, whole):
    root = str(tmp_path)
    made = tools.new("person", name, qualifier=qualifier, data_dir=root)
    tools.rename(made["key"], "Anna Weber", data_dir=root)
    files = entry_files(tmp_path)
    assert said(files, small) == [], "a word of the old name is no name in small letters"
    assert said(files, alone) == [alone.removeprefix("ask ")]
    assert said(files, whole) == [whole.removeprefix("ask ")]


def test_an_alias_that_no_old_id_starts_with_is_no_former_name():
    files = {}
    person(files, "matilda-x", "Matilda X", ["tilly", "Aunt Tilly", "aunt-till", "Тётя Тилли"])
    assert said(files, "can tilly open the page?") == ["tilly"]


@pytest.mark.parametrize(
    "head",
    [
        "aka: [Abe]\nlinks: [\n",  # no name, and another line is broken
        "aka: [Abe]\nborn: 2026-02-31\n",  # a date that is none
        "name: Bram Tester\naka: [Abe]\n@todo: ask\n",
        "name: Bram Tester\naka: [Abe]\n`todo`: ask\n",
        "name: Bram Tester\naka:\n- Abe\n%todo\n",
        "name: Bram Tester\n@todo\naka: [Abe]\n",
        "name: [\naka: [Abe]\n",
    ],
)
def test_a_line_that_is_no_yaml_costs_no_other_line(head):
    files = {"people/bram-tester/PROFILE.md": f"---\n{head}---\n"}
    assert "Abe" in _frontmatter(files["people/bram-tester/PROFILE.md"])["aka"]
    assert said(files, "ask Abe") == ["Abe"]


def test_a_name_is_kept_when_the_aka_cannot_be_read():
    files = {"people/x/PROFILE.md": "---\nname: Bram Tester\naka: [Abe\nlinks: {\n---\n"}
    assert said(files, "ask Bram") == ["Bram"]


@pytest.mark.parametrize(
    ("prompt", "found"),
    [
        ("add Anna LeBlanc", False), ("add Anna DeVries", False), ("add Anna DiExample", False), ("add Anna VanDyke", False),
        ("add Anna FitzExample", False), ("add Anna Weber-LeBlanc", False), ("add Anna MacDonald's file", False),
        ("give Anna DevOps access", True), ("give Anna GitHub access", True), ("tell Anna LaTeX is fine", True), ("ask Anna DM me", True),
        ("add Anna Page", True),
    ],
)  # fmt: skip
def test_a_surname_with_a_capital_inside_is_somebody_elses(prompt, found):
    files = {}
    person(files, "anna-page", "Anna Page")
    assert bool(said(files, prompt)) is found


@pytest.mark.parametrize(
    ("prompt", "names"),
    [
        ("Ada Lovelace and the other Ada", ["Ada Lovelace", "Ada"]),
        ("mail Ada Lovelace. Another Ada wrote too", ["Ada Lovelace", "Ada"]),
        ("Ada Lovelace et l'autre Ada", ["Ada Lovelace", "Ada"]),
        ("Ada wrote; Ada Lovelace did not, the other Ada did", ["Ada", "Ada Lovelace"]),
        ("mail Ada Lovelace. Ada knows why", ["Ada Lovelace"]),
        ("mail Ada Lovelace and the others. Ada knows why", ["Ada Lovelace"]),
        ("mail Ada Lovelace and the other, Ada knows why", ["Ada Lovelace"]),
        ("the other Ada Lovelace", ["Ada Lovelace"]),
    ],
)
def test_the_other_one_of_a_name_is_asked_about(prompt, names):
    files = {}
    person(files, "ada-l", "Ada Lovelace")
    person(files, "ada-b", "Ada Babbage")
    assert said(files, prompt) == names
    asked = [line for line in lines_for(prompt, names_in(files)) if "ask which" in line]
    assert len(asked) == names.count("Ada")
