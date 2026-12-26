"""The brief carries the person's own Reach bullets and the Norms of the orgs they belong to (#71), behind the ceiling."""

import json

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


CLEAR = {"label": "clear", "label_source": "operator"}


def _link(**kw):
    return dump_yaml({"links": [{"to": "org:acme", "source": "operator", **kw}]})


def _w(store, put, norms, *, org_meta=None, links=None, reach="- Email. [source: operator]"):
    put(store, "orgs/acme", meta={"name": "Acme", **(org_meta or {})}, body=f"## Norms\n{norms}\n")
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, body=f"## Reach\n{reach}\n", files={"links.yaml": links or _link()})


def _pub(store, **kw):
    return compose_brief(store, "people/ada-lovelace", ref="github:example/app#12", audience_reader=lambda r: PUBLIC, today=TODAY, **kw)


def test_fenced_or_heading_label_in_org_norms_stays_out(store, put):
    _w(store, put, "- Topic A. [source: operator]\n```\nOsprey room [label: red]\n```\n### Osprey war room [label: red]", org_meta=CLEAR)
    assert "Osprey" not in json.dumps(_pub(store))


def test_fenced_label_in_reach_stays_out(store, put):
    _w(store, put, "- ok [source: operator]", reach="- Email. [source: operator]\n```\ncell 555-0100 [label: red]\n```")
    assert "555-0100" not in json.dumps(_pub(store))


def test_only_current_links_bring_org_norms(store, put):
    for kw in ({"until": TODAY}, {"since": "2027-01-01"}, {"until": "March 2020"}):
        _w(store, put, "- Topic A. [source: operator]", links=_link(**kw))
        assert compose_brief(store, "people/ada-lovelace", today=TODAY)["org_norms"] == [], kw


def test_unsourced_org_norms_are_flagged(store, put):
    _w(store, put, "- Unsourced routing rule.")
    b = compose_brief(store, "people/ada-lovelace", today=TODAY)
    assert "Unsourced routing rule" not in b["text"] or b["lint"]["errors"] > 0


def test_org_named_as_project_is_shown_and_counted_once(store, put):
    _w(store, put, "- Topic A. [source: operator]")
    assert compose_brief(store, "people/ada-lovelace", project="org:acme", today=TODAY)["text"].count("Topic A") == 1
    _w(store, put, "- Topic A. [source: operator]", org_meta={"label": "amber", "label_source": "operator"})
    assert {"entity": "org:acme", "count": 1} in _pub(store, project="org:acme")["withheld"]


def test_verdict_brief_leaves_out_org_channel_norms(store, put):
    _w(store, put, "- Topic A. [source: operator]")
    assert "Topic A" not in compose_brief(store, "people/ada-lovelace", purpose="verdict", today=TODAY)["text"]


def test_expired_reach_line_is_dropped(store, put):
    _w(store, put, "- ok [source: operator]", reach="- Use the hotel phone. (until: 2020-01-01) [source: operator]")
    assert "hotel phone" not in compose_brief(store, "people/ada-lovelace", today=TODAY)["text"]


def test_a_line_above_the_ceiling_in_a_visible_org_is_minimised_and_counted(store, put):
    _w(store, put, "- Topic A. [source: operator]\n- Osprey. [label: amber] [source: operator]", org_meta=CLEAR)
    b = _pub(store)
    assert "Topic A" in b["text"] and "Osprey" not in json.dumps(b)
    assert {"entity": "org:acme", "count": 1} in b["withheld"]


def test_an_unreadable_linked_org_does_not_crash_the_brief(store, put):
    _w(store, put, "- ok [source: operator]")
    if store.root is None:
        return
    path = store.root / "orgs/acme/PROFILE.md"
    path.chmod(0)
    try:
        compose_brief(store, "people/ada-lovelace", today=TODAY)
    finally:
        path.chmod(0o644)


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


def test_the_brief_lists_only_the_affiliations_of_today(store, put):
    links = [
        {"to": "org:acme", "relation": "member"},
        {"to": "org:birch", "relation": "member", "until": "2020-01-31"},
        {"to": "org:cedar", "relation": "adviser", "until": "2099-01-31"},
        {"to": "org:dune", "relation": "member", "since": "2099-01-31"},
        {"to": "org:elm", "relation": "member", "until": "soon"},
    ]
    put(store, "people/ada-lovelace", meta={"name": "Ada Lovelace"}, files={"links.yaml": dump_yaml({"links": links})})
    brief = compose_brief(store, "people/ada-lovelace", today=TODAY)
    assert brief["affiliations"] == ["org:acme · member", "org:cedar · adviser", "org:elm · member · a date that cannot be read"]
    assert "birch" not in brief["text"].split("## Affiliations", 1)[1].split("\n## ", 1)[0]
