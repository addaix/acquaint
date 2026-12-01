"""The brief carries the person's own Reach bullets and the Norms of the orgs they belong to (#71), behind the ceiling."""

from acquaint.brief import compose_brief
from acquaint.records import dump_yaml

from test_brief_ceiling import PUBLIC
from test_disclosure_schema import TODAY

REACH = "- Work topics go to the team chat, in the channel for the topic. [source: operator]"
NORMS = "- Topic A goes to channel X, topic B to channel Y. [source: operator]"
LINK = dump_yaml({"links": [{"to": "org:acme", "relation": "member", "source": "operator"}]})


def _world(store, put, *, org_meta=None, linked=True):
    put(store, "orgs/acme", meta={"name": "Acme", **(org_meta or {})}, body=f"## Norms\n{NORMS}\n")
    put(
        store,
        "people/ada-lovelace",
        meta={"name": "Ada Lovelace"},
        body=f"## Reach\n{REACH}\n",
        files={"links.yaml": LINK} if linked else {},
    )


def test_the_brief_carries_the_persons_reach_bullets_after_the_computed_channel(store, put):
    _world(store, put)
    text = compose_brief(store, "people/ada-lovelace", today=TODAY)["text"]
    section = text.split("## How to reach them", 1)[1].split("\n## ", 1)[0]
    assert "Work topics go to the team chat" in section


def test_the_brief_carries_the_norms_of_the_orgs_the_person_belongs_to(store, put):
    _world(store, put)
    brief = compose_brief(store, "people/ada-lovelace", today=TODAY)
    assert "Topic A goes to channel X" in brief["text"]
    assert [o["org"] for o in brief["org_norms"]] == ["org:acme"]
    assert "Norms of org:acme" in brief["text"]


def test_a_person_with_no_link_to_the_org_does_not_get_its_norms(store, put):
    _world(store, put, linked=False)
    assert "Topic A goes to channel X" not in compose_brief(store, "people/ada-lovelace", today=TODAY)["text"]


def test_an_org_may_be_named_as_the_project(store, put):
    _world(store, put, linked=False)
    brief = compose_brief(store, "people/ada-lovelace", project="org:acme", today=TODAY)
    assert "Topic A goes to channel X" in brief["project_norms"]


def test_an_org_above_the_ceiling_leaves_its_norms_out_and_is_counted(store, put):
    _world(store, put, org_meta={"label": "amber", "label_source": "operator"})
    brief = compose_brief(
        store, "people/ada-lovelace", ref="github:example/app#12", audience_reader=lambda ref: PUBLIC, today=TODAY
    )
    assert "Topic A goes to channel X" not in brief["text"] and brief["org_norms"] == []
    assert any(row["entity"] == "org:acme" for row in brief["withheld"])


def test_reach_bullets_with_a_label_above_the_ceiling_are_withheld(store, put):
    put(
        store,
        "people/ada-lovelace",
        meta={"name": "Ada Lovelace"},
        body="## Reach\n- The private line is the one to use. [label: red] [source: operator]\n- Email works too. [source: operator]\n",
    )
    brief = compose_brief(
        store, "people/ada-lovelace", ref="github:example/app#12", audience_reader=lambda ref: PUBLIC, today=TODAY
    )
    assert "private line" not in brief["text"] and "Email works too" in brief["text"]
    assert {"entity": "person:ada-lovelace", "count": 1} in brief["withheld"]
