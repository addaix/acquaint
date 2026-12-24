"""The brief at write time: the ceiling, what not to identify, what is withheld, what was already told.

Built on the A1 fixture store (``test_disclosure_schema.build``). Every person, project and
organisation here is invented.
"""

import json
import sys
import types

import pytest

from acquaint import tools
from acquaint.brief import compose_brief
from acquaint.edit import append_observation
from acquaint.records import dump_yaml
from acquaint.store import AcquaintError, Store
from test_disclosure_schema import ADA, HERON, TODAY, build

SEALED_FACT = "Asked when the bird project ships"
PUBLIC = {"ref": "github:example/app#12", "scope": "public", "complete": False, "readers": []}
ONLY_ADA = {
    "ref": "email:ada@example.org",
    "scope": "named",
    "complete": True,
    "readers": [{"channel": "email", "native_id": "ada@example.org"}],
}
NEW_KEYS = {"ceiling", "do_not_identify", "withheld", "already_told", "already_said", "already_said_older", "register_context", "reach_held_addresses"}


def _fixture(store, put):
    build(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml(
        {"identities": [{"platform": "email", "value": "ada@example.org", "source": "operator"}]}
    )
    return store


def _dump(result):
    return json.dumps(result, ensure_ascii=False)


def _section(text, heading):
    return text.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]


def _entities(result):
    return [d["entity"] for d in result["do_not_identify"]]


def _public_behaviour(result):
    text = result["text"]
    assert "world-readable" in result["ceiling"]["line"] and "write for a stranger" in result["ceiling"]["line"]
    assert text.index("## Ceiling") < text.index("## Writing card")
    assert "project:heron" in _entities(result) and "person:ada" not in _entities(result), "not the recipient's own record"
    assert result["withheld"] == [{"entity": "person:ada", "count": 1}]
    assert SEALED_FACT not in _dump(result)


# --------------------------------------------------------------------- acceptance


def test_a_public_audience_file_sets_a_strangers_ceiling(tmp_path, put, monkeypatch, capsys):
    data = tmp_path / "data"
    _fixture(Store(data), put)
    public = tmp_path / "public.json"
    public.write_text(json.dumps(PUBLIC), encoding="utf-8")
    from acquaint.__main__ import main

    monkeypatch.setenv("ACQUAINT_DATA_DIR", str(data))
    with pytest.raises(SystemExit) as exited:
        main(["brief", "ada", "--purpose", "reply", "--audience-json", str(public)])
    out = capsys.readouterr().out
    assert exited.value.code == 0
    assert "world-readable" in _section(out, "Ceiling") and "write for a stranger" in _section(out, "Ceiling")
    assert "project:heron" in _section(out, "Do not identify")
    assert "person:ada: 1 fact" in _section(out, "Withheld")
    assert out.index("## Ceiling") < out.index("## Writing card")
    assert SEALED_FACT not in out
    _public_behaviour(compose_brief(Store(data), ADA, purpose="reply", audience=PUBLIC))


def test_a_named_audience_of_ada_alone_hides_nothing(store, put):
    result = compose_brief(_fixture(store, put), ADA, purpose="reply", audience=ONLY_ADA, today=TODAY)
    assert "project:heron" not in _entities(result)
    assert result["withheld"] == [] and SEALED_FACT in _dump(result)


def test_an_email_to_ada_is_judged_by_ada_even_though_it_can_be_forwarded(store, put):
    """Discussion 32 §4.4: forwarding is accepted, so an incomplete email to Ada keeps what Ada may read, seals on others included."""
    email = {**ONLY_ADA, "complete": False}
    result = compose_brief(_fixture(store, put), ADA, purpose="reply", audience=email, today=TODAY)
    assert "project:heron" not in _entities(result)
    assert result["withheld"] == [] and SEALED_FACT in _dump(result)
    assert "judged by the readers it names" in result["ceiling"]["line"]


class _FakeAudience:
    def __init__(self, data):
        self.data = data

    def to_dict(self):
        return dict(self.data)

    def in_words(self):
        return "world-readable; emailed to watchers and participants; not retractable"


def test_a_ref_asks_correspond_for_the_audience(store, put, monkeypatch):
    asked = []
    fake = types.ModuleType("correspond")
    fake.audience = lambda ref: asked.append(ref) or _FakeAudience({**PUBLIC, "ref": ref})
    monkeypatch.setitem(sys.modules, "correspond", fake)
    result = compose_brief(_fixture(store, put), ADA, purpose="reply", ref="github:example/app#12", today=TODAY)
    assert asked == ["github:example/app#12"]
    assert result["ceiling"]["audience"].startswith("world-readable; emailed to watchers")
    _public_behaviour(result)


def test_a_ref_without_correspond_is_treated_as_public(store, put, monkeypatch):
    monkeypatch.setitem(sys.modules, "correspond", None)  # import correspond now raises ImportError
    result = compose_brief(_fixture(store, put), ADA, purpose="reply", ref="github:example/app#12", today=TODAY)
    assert any("audience unknown; treated as public" in w for w in result["warnings"])
    _public_behaviour(result)


def test_without_a_ref_or_an_audience_the_brief_is_unchanged(store, put):
    result = compose_brief(_fixture(store, put), ADA, purpose="reply", today=TODAY)
    assert not NEW_KEYS & set(result)
    assert "## Ceiling" not in result["text"] and SEALED_FACT in result["text"]


def test_liaise_writing_card_still_reads_the_summary(tmp_path, put):
    """``liaise.gate.writing_card`` calls ``acquaint.brief(recipient, purpose=…)`` and reads ``summary``."""
    data = str(tmp_path / "data")
    _fixture(Store(data), put)
    plain = tools.brief("ada", purpose="reply", data_dir=data)
    ceiling = tools.brief("ada", purpose="reply", audience=json.dumps(PUBLIC), data_dir=data)
    assert plain["summary"] == ceiling["summary"] == "brief for Ada Example (reply)"
    assert not NEW_KEYS & set(plain) and NEW_KEYS <= set(ceiling)


# ---------------------------------------------------------------- minimisation


def test_tagged_lines_above_the_ceiling_leave_every_section(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/PROFILE.md"] += (
        "\n## Write to them\n"
        "- Mention the October date for Heron. [label: amber] [source: operator]\n"
        "- Short replies. [source: operator]\n"
        "- A line with a broken tag. [label amber] [source: operator]\n"
    )
    store.files[f"{ADA}/views.md"] = "## Positions\n- Prefers the red plan. [label: red] [source: operator]\n- Likes tests. [source: operator]\n"
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    dumped = _dump(public)
    assert "October" not in dumped and "broken tag" not in dumped and "red plan" not in dumped
    assert "Short replies" in public["card"]["Write to them"] and "Likes tests" in public["views"]
    assert public["withheld"] == [{"entity": "person:ada", "count": 4}]
    named = compose_brief(store, ADA, purpose="reply", audience=ONLY_ADA, today=TODAY)
    assert "October" in named["card"]["Write to them"] and "red plan" not in _dump(named), "Ada is open (amber), not red"
    assert "broken tag" not in _dump(named), "a malformed tag is withheld from everyone"
    assert named["withheld"] == [{"entity": "person:ada", "count": 2}]


def test_the_norms_of_a_project_above_the_ceiling_stay_out(store, put):
    _fixture(store, put)
    store.files["projects/heron/PROFILE.md"] += "\n## Norms\n- Weekly sync on Thursdays about the migration. [source: operator]\n"
    public = compose_brief(store, ADA, purpose="reply", project="heron", audience=PUBLIC, today=TODAY)
    assert "Thursdays" not in _dump(public) and {"entity": "project:heron", "count": 1} in public["withheld"]
    named = compose_brief(store, ADA, purpose="reply", project="heron", audience=ONLY_ADA, today=TODAY)
    assert "Thursdays" in named["project_norms"]


def test_channel_rules_naming_a_project_above_the_ceiling_say_nothing_of_it(store, put):
    """#110: a rule's ``when``, ``rule_from``, ``note`` and ``source`` are held to the ceiling."""
    _fixture(store, put)
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {"project": "heron"}, "do": {"channel": "email"}, "source": "operator: heron threads go by email"},
        {"when": {}, "do": "write to the Heron list first", "source": "operator"},
    ]})
    store.files[f"{HERON}/rules.yaml"] = dump_yaml({"rules": [{"when": {}, "do": {"channel": "email"}, "source": "operator"}]})
    public = compose_brief(store, ADA, purpose="reply", project="heron", audience=PUBLIC, today=TODAY)
    assert "heron" not in json.dumps(public["reach"]).lower()
    [email] = [ch for ch in public["reach"] if ch["channel"] == "email"]  # still offered
    assert email["when"] == email["source"] == "(withheld by the ceiling)"  # never None: "any context"
    held = next(row["count"] for row in public["withheld"] if row["entity"] == "reach")
    assert held == 3  # the when, the source, and the rule whose instruction names Heron
    assert "channel rule(s) or rule detail(s)" in _section(public["text"], "Withheld")
    assert "heron" not in _section(public["text"], "How to reach them").lower()
    named = compose_brief(store, ADA, purpose="reply", project="heron", audience=ONLY_ADA, today=TODAY)
    assert "heron" in json.dumps(named["reach"]).lower()
    assert all(row["entity"] != "reach" for row in named["withheld"])


def test_who_said_a_rule_is_not_read_as_a_record_name(store, put):
    """A ``source`` starting ``self:`` is not hidden because a record is named "self"; a
    source starting with a hidden record's name is."""
    _fixture(store, put)
    put(store, "people/self", meta={"name": "Self"})
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "email", "address": "ada.side@example.net"}, "source": 'self: "write here"'},
        {"when": {}, "do": {"channel": "signal"}, "source": "heron: their channel"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert "person:self" in _entities(public)
    by = {ch["channel"]: ch for ch in public["reach"]}
    assert by["email"]["source"] == 'self: "write here"' and by["email"]["address"] == "ada.side@example.net"
    assert by["signal"]["source"] == "(withheld by the ceiling)"


def test_an_address_at_a_hidden_org_is_kept_and_a_hidden_conversation_is_left_out(store, put):
    _fixture(store, put)
    put(store, "orgs/example", meta={"name": "Example"})
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "email", "address": "ada@example.org"}, "source": "operator"},
        {"when": {}, "do": {"channel": "slack", "address": "slack:#heron-launch"}, "source": "operator"},
        {"when": {}, "do": {"channel": "heron-standup"}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert "org:example" in _entities(public)
    assert [(ch["channel"], ch["address"]) for ch in public["reach"]] == [("email", "ada@example.org")]
    assert {"entity": "reach", "count": 2} in public["withheld"]
    named = compose_brief(store, ADA, purpose="reply", audience=ONLY_ADA, today=TODAY)
    assert "slack:#heron-launch" in json.dumps(named["reach"])


@pytest.mark.parametrize("address", [
    "slack:@heron-bot", "github:@heron", "telegram:@heron_launch",
    "mastodon:@heronlaunch@example.org", "matrix:@heron-bot:matrix.org", "heron-team@example.org",
    "xmpp:ada" + "@" + "heron.chat", "slack:U123" + "@" + "heron-launch.slack.com", "https://mastodon.social/@heron.launch",
])
def test_a_handle_behind_an_at_sign_is_judged_whole(store, put, address):
    _fixture(store, put)
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": address.split(":")[0] if ":" in address else "email", "address": address}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert "heron" not in json.dumps(public["reach"]).lower()
    assert {"entity": "reach", "count": 1} in public["withheld"]


def test_the_persons_own_identities_are_kept(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "github", "value": "adal", "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert [ch["address"] for ch in public["reach"]] == ["github:adal"]
    assert all(row["entity"] != "reach" for row in public["withheld"])
    # a rule stating one of her own addresses is her own address too
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "github", "address": "adal"}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert [ch["address"] for ch in public["reach"]] == ["adal"]
    # on another platform, or as a relay, the same words are judged by name
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "slack", "address": "heronfan"}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert "heronfan" not in json.dumps(public["reach"])
    # a status written loosely is still active
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "github", "value": "adal", "status": "Active ", "source": "operator"},
    ]})
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": []})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert [ch["address"] for ch in public["reach"]] == ["github:adal"]
    # a relay is shared, not hers: its fallback address is judged by name
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "slack", "value": "#heron-launch", "status": "relay", "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert "heron" not in json.dumps(public["reach"]).lower()
    assert {"entity": "reach", "count": 1} in public["withheld"]


def test_a_mailto_identity_is_her_email_on_an_email_rule(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "mailto", "value": "ada.l@example.org", "source": "operator"},
    ]})
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "email", "address": "ada.l@example.org"}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert [ch["address"] for ch in public["reach"]] == ["ada.l@example.org"]


def test_already_told_comes_from_interaction_entries(store, put):
    _fixture(store, put)
    append_observation(store, ADA, "sent the export note", kind="interaction", disclosed=["heron"], today=TODAY)
    result = compose_brief(store, ADA, purpose="reply", audience=ONLY_ADA, today=TODAY)
    assert [(t["entity"], t["date"]) for t in result["already_told"]] == [("project:heron", TODAY)]
    assert "project:heron" in _section(result["text"], "Already told")


def test_a_ref_and_an_audience_together_are_refused(store, put):
    with pytest.raises(AcquaintError, match="not both"):
        compose_brief(_fixture(store, put), ADA, ref="github:example/app#12", audience=PUBLIC, today=TODAY)


def test_a_verdict_brief_never_drops_the_ceiling_sections(store, put):
    """``sections`` narrows a brief, but never what bounds its audience."""
    text = compose_brief(_fixture(store, put), ADA, purpose="verdict", audience=PUBLIC, today=TODAY)["text"]
    for always in ("## Ceiling", "## Do not identify", "## Withheld", "## Already told"):
        assert always in text, always
    assert "## Writing card" not in text


def test_a_relay_listed_first_does_not_hide_her_active_address(store, put):
    from acquaint.lookup import _address

    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "slack", "value": "#heron-launch", "status": "relay", "source": "operator"},
        {"platform": "slack", "value": "ada", "source": "operator"},
    ]})
    entity = store[ADA]
    assert _address(entity, "slack") == ("slack:ada", None)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "slack", "value": "#heron-launch", "status": "relay", "source": "operator"},
    ]})
    assert _address(store[ADA], "slack")[0] == "slack:#heron-launch"  # a lone relay is still offered


def test_an_own_handle_that_names_a_hidden_record_is_held_and_a_relay_is_judged_by_its_domain(store, put):
    """Decided on #121 (the safer reading): the exemption for her own identities does not cover naming another hidden record, and a relay's domain counts."""
    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "github", "value": "heronfan", "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert "heronfan" not in json.dumps(public["reach"])
    for address, shown in (("team@" + "heron-launch.example" + ".org", []), ("team@example.org", ["team@example.org"])):
        store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
            {"when": {}, "do": {"channel": "email", "address": address}, "source": "operator"},
        ]})
        public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
        assert [ch["address"] for ch in public["reach"]] == shown, address


def test_when_only_her_addresses_are_held_back_the_brief_says_addresses(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "slack", "value": "#heron-launch", "status": "relay", "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert public["reach_held_addresses"] == 1
    assert "The addresses from the identity records are held back by the ceiling." in public["text"]
    assert "address(es) taken from the identity records" in public["text"]
    assert "Every channel rule here is held back" not in public["text"]


def test_when_a_rule_is_held_back_too_the_brief_keeps_the_channel_rule_wording(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "heron-standup"}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert public["reach_held_addresses"] == 0
    assert "addresses from the identity records are" not in public["text"]


def test_a_loosely_written_status_reads_the_same_everywhere():
    from acquaint.lookup import identity_status

    assert identity_status({"status": "Active "}) == "active" and identity_status({}) == "active"
    from acquaint.meta import _github_login

    class P:
        identities = [{"platform": "github", "value": "ada", "status": " ACTIVE "}]

    assert _github_login(P()) == "ada"


def test_a_dropped_rule_and_a_dropped_address_use_the_rule_wording_in_both_sections(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "slack", "value": "#heron-launch", "status": "relay", "source": "operator"},
    ]})
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "slack"}, "source": "operator"},
        {"when": {}, "do": {"channel": "heron-standup"}, "source": "operator"},
    ]})
    public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
    assert public["reach"] == [] and public["reach_held_addresses"] == 1
    assert "Every channel rule here is held back" in public["text"]
    assert "channel rule(s) or rule detail(s)" in public["text"]
    assert "from the identity records" not in public["text"]


def test_the_fallback_addresses_list_an_active_identity_before_a_relay(store, put):
    from acquaint.lookup import reach_channels

    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "slack", "value": "#general", "status": "relay", "source": "operator"},
        {"platform": "slack", "value": "ada", "source": "operator"},
    ]})
    rows = reach_channels(store, ADA)["channels"]
    assert [r["address"] for r in rows] == ["slack:ada", "slack:#general"]


def test_her_own_address_is_recognised_without_case_or_a_mailto_prefix(store, put):
    _fixture(store, put)
    store.files[f"{ADA}/identities.yaml"] = dump_yaml({"identities": [
        {"platform": "email", "value": "Ada.L@Example.org", "source": "operator"},
    ]})
    for written in ("ada.l@example.org", "mailto:ADA.L@example.org"):
        store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [
            {"when": {}, "do": {"channel": "email", "address": written}, "source": "operator"},
        ]})
        public = compose_brief(store, ADA, purpose="reply", audience=PUBLIC, today=TODAY)
        assert [ch["address"] for ch in public["reach"]] == [written], written


@pytest.mark.parametrize("project", ["heron", "projects/heron"])
def test_the_rules_of_a_project_above_the_ceiling_place_no_channel(store, put, project):
    _fixture(store, put)
    store.files[f"{ADA}/rules.yaml"] = dump_yaml({"rules": [{"when": {}, "do": {"channel": "email"}, "source": "operator"}]})
    store.files[f"{HERON}/rules.yaml"] = dump_yaml({"rules": [
        {"when": {}, "do": {"channel": "email", "address": "desk@example.net"}, "source": "operator"},
        {"when": {}, "do": "ask at the front desk before noon", "source": "operator"},
    ]})
    own = compose_brief(store, ADA, purpose="reply", project=project, today=TODAY)
    assert "desk@example.net" in own["text"] and "front desk" in own["text"], "no audience: nothing is held back"
    public = compose_brief(store, ADA, purpose="reply", project=project, audience=PUBLIC, today=TODAY)
    assert [(ch["channel"], ch["address"]) for ch in public["reach"]] == [("email", "email:ada@example.org")]
    assert "desk" not in _dump(public)
    assert {"entity": "reach", "count": 2} in public["withheld"]
    assert "2 channel rule(s) or rule detail(s) of, or naming, a record above the ceiling" in public["text"]
    del store.files[f"{ADA}/rules.yaml"]
    alone = compose_brief(store, ADA, purpose="reply", project=project, audience=PUBLIC, today=TODAY)
    assert "no channel rules match this context" in alone["gaps"], "as when that project states none"
