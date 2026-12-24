"""Names the prompt hook missed or misread (#150). Everybody here is invented."""

import json
import time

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
        "name: Bram Tester\nsome words\naka: [Abe]\n",
        "name: Bram Tester\n*todo* ask\naka: [Abe]\n",
        "name: Bram Tester\naka: [Abe]\n(todo)\nmore\n",
        "name: Bram Tester\naka: [Abe]\n\tq\n",
        "name: Bram Tester\n<<<<<<< HEAD\naka: [Abe]\n=======\naka: [Abe, Bo]\n>>>>>>> x\n",
    ],
)
def test_a_line_that_is_no_yaml_costs_no_other_line(head):
    files = {"people/bram-tester/PROFILE.md": f"---\n{head}---\n"}
    assert "Abe" in _frontmatter(files["people/bram-tester/PROFILE.md"])["aka"]
    assert said(files, "ask Abe") == ["Abe"]


@pytest.mark.parametrize("line", ["some words", "]", "- ask", "<<<<<<< HEAD"])
def test_the_name_above_a_broken_line_is_kept(line):
    files = {"people/x/PROFILE.md": f"---\nname: Bram Tester\n{line}\naka: [Abe]\n---\n"}
    assert said(files, "ask Bram, then Abe") == ["Bram"], "one person, said once"


@pytest.mark.parametrize("name", ["name: Anna Page: designer", 'name: "Anna Page', "nom: Anna Page"])
def test_without_a_name_the_words_of_the_aka_need_a_capital(name):
    """`acquaint new` puts every word of the name there: "page" is nobody."""
    files = {"people/anna-page/PROFILE.md": f"---\n{name}\naka: [Anna, Page, Annie P]\nlinks: [\n---\n"}
    for prompt in ("can you open the page?", "add anna weber", "Page the team"):
        assert said(files, prompt) == [], prompt
    assert said(files, "ask Anna") == ["Anna"]
    assert said(files, "mail annie p") == ["annie p"]


def test_a_name_is_kept_when_the_aka_cannot_be_read():
    files = {"people/x/PROFILE.md": "---\nname: Bram Tester\naka: [Abe\nlinks: {\n---\n"}
    assert said(files, "ask Bram") == ["Bram"]


@pytest.mark.parametrize(
    ("prompt", "found"),
    [
        ("add Anna LeBlanc", False), ("add Anna DeVries", False), ("add Anna DiExample", False), ("add Anna VanDyke", False),
        ("add Anna DaExample", False), ("add Anna DuExample", False), ("add Anna LaExample", False), ("add Anna DesExample", False),
        ("add Anna DelExample", False), ("add Anna VonExample", False), ("add Anna DeLaExample", False), ("add Anna VanDerExample", False),
        ("add Anna VanDenExample", False), ("add Anna DosExample", False), ("add Anna DellaExample", False), ("add Anna StExample", False),
        ("add Anna Weber-O'Example", False), ("add Anna FitzExample", False), ("add Anna Weber-LeBlanc", False), ("add Anna MacDonald's file", False),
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
        ("tell each other Ada is away, and Ada Lovelace too", ["Ada Lovelace"]),
        ("tell one another Ada is away, and Ada Lovelace too", ["Ada Lovelace"]),
        ("Ada Lovelace is one, another Ada is away", ["Ada Lovelace", "Ada"]),
        ("mail Ada Lovelace, and the one other Ada", ["Ada Lovelace", "Ada"]),
        ("mail Ada Lovelace and the others. Ada knows why", ["Ada Lovelace"]),
        ("mail Ada Lovelace and the other, Ada knows why", ["Ada Lovelace"]),
        ("the other Ada Lovelace", ["Ada Lovelace"]),
        ("Ada Lovelace und die andere Ada", ["Ada Lovelace", "Ada"]),
        ("Ada Lovelace, und der anderen Ada auch", ["Ada Lovelace", "Ada"]),
        ("Ada Lovelace and Ada Babbage, and the other Ada", ["Ada Lovelace", "Ada Babbage"]),
    ],
)
def test_the_other_one_of_a_name_is_asked_about(prompt, names):
    files = {}
    person(files, "ada-l", "Ada Lovelace")
    person(files, "ada-b", "Ada Babbage")
    assert said(files, prompt) == names
    asked = [line for line in lines_for(prompt, names_in(files)) if "ask which" in line]
    assert len(asked) == names.count("Ada")
    assert not any("ada-l" in line for line in asked), "the one who was named is not the other one"


def test_the_other_ada_is_not_the_only_one_known():
    files = {}
    person(files, "ada-l", "Ada Lovelace", ["Countess"])
    for prompt in ("another Ada wrote", "mail the other Ada", "the other Countess"):
        assert said(files, prompt) == []
    assert said(files, "another Ada wrote to Ada Lovelace") == ["Ada Lovelace"]


def test_five_people_named_in_full_are_still_said_with_the_other_one():
    files, names = {}, ["Ada Abel", "Ada Babel", "Ada Cabel", "Ada Dabel", "Ada Ebel"]
    for name in names:
        person(files, name.lower().replace(" ", "-"), name)
    assert said(files, ", ".join(names) + " or the other Ada") == names


@pytest.mark.parametrize("name", ["Anna Page (Анна)", "Anna Анна Page"])
def test_a_former_name_may_have_a_word_in_another_script(name):
    files = {}
    person(files, "vera-weber", "Vera Weber", ["Vera", name, "Anna", "Page", "anna-page--acme"])
    assert said(files, "open the page") == []


def _seconds(call):
    """The best of three, so that a busy machine does not count."""
    times = []
    for _ in range(3):
        start = time.perf_counter()
        call()
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.parametrize("part", ["Data", "Design", "Van", "DeLa", "Lead"])
def test_a_long_compound_after_a_name_takes_no_time(part):
    files = {}
    person(files, "anna-page", "Anna Page")
    prompt = "ask Anna " + "-".join([part] * 300) + "-X"
    assert _seconds(lambda: said(files, prompt)) < 0.5


def test_a_record_full_of_names_and_ids_takes_no_time():
    files = {}
    ids = [f"ab{n}-cd{n}--x" for n in range(1000)]
    person(files, "anna-page", "Anna Page", [f"Xy{n} Zw{n}" for n in range(1000)] + ids)
    assert _seconds(lambda: list(names_in(files))) < 0.5


def test_a_broken_record_takes_no_time():
    text = "---\n(\n" + "aka: [\n" * 8000 + "---\n"
    assert _seconds(lambda: _frontmatter(text)) < 0.5


def test_a_long_damaged_entry_is_not_read_again_line_by_line(monkeypatch):
    from acquaint import prompt_names

    tried = []
    mapping = prompt_names._mapping
    monkeypatch.setattr(prompt_names, "_mapping", lambda text: tried.append(len(text)) or mapping(text))
    lines = ",\n  ".join(f"Bram{n}" for n in range(5000))
    assert _frontmatter(f"---\nname: Ada Lovelace\naka: [{lines}\n---\n") == {"name": "Ada Lovelace"}
    assert len([size for size in tried if size > 4000]) == 3, "both entries, all of it, and the aka alone"
    tried.clear()
    assert _frontmatter("---\nname: Ada Lovelace\naka: [Bram]\n  no yaml [\n---\n")["aka"] == ["Bram"], "a short one is"


def test_a_record_with_no_name_needs_a_capital_as_the_readme_says():
    files = {"people/abraham-example/PROFILE.md": "---\naka: [bram]\n---\n"}
    assert said(files, "ask bram") == [] and said(files, "ask Bram") == ["Bram"]
