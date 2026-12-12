"""The deterministic deslop check: tiers by tolerance, counted rules, blocklists, the catalogue seam, ordinary courtesy."""

import pytest

from acquaint import tools
from acquaint.deslop import lint_text, recipient_card
from acquaint.store import Store

# Two genuine contrastive-negation constructions. The second used to read "not only
# fast, but also simple" -- which is the ordinary English correlative, not the model's
# antithesis habit, and `ductus` stopped matching it after measuring that it implicated
# 19 human-written documents and zero machine-written spans. Telling a writer to remove
# "not only X but also Y" was bad advice, so the narrowing is right here too.
CONTRASTIVE = "This isn't just a tool, it's a new way of working. It is not merely fast, but also simple."
TRIADS = "It is fast, simple, and cheap. We tested speed, memory, and cost. Teams, partners, and clients like it."
CLEAN = "The export will be ready on Friday. Can you grant read access to the sales folder by Thursday? If not, I will send a zip instead."


def _enforced(result):
    return sorted({f["rule"] for f in result["findings"] if f["enforced"]})


@pytest.mark.parametrize("tolerance", ["tolerant", "neutral", "averse", "unknown"])
def test_clean_text_passes_at_every_tolerance(tolerance):
    assert lint_text(CLEAN, tolerance=tolerance)["ok"]


@pytest.mark.parametrize(
    "text, tolerance, ok",
    [
        (CONTRASTIVE, "tolerant", True),   # W is not enforced for a tolerant reader
        (CONTRASTIVE, "neutral", False),   # two constructions, one allowed
        (TRIADS, "neutral", True),         # S is reported, not enforced
        (TRIADS, "averse", False),
        ("Hi [ASK: first name], the export lands Friday.", "tolerant", False),  # E always
    ],
)
def test_tolerance_decides_what_is_enforced(text, tolerance, ok):
    result = lint_text(text, tolerance=tolerance)
    assert result["ok"] is ok
    assert result["findings"], "findings are reported even when not enforced"


@pytest.mark.parametrize(
    "text",
    [
        "I hope this finds you well. The export is ready.",
        "Happy to help with the export.",
        "Let me know if you'd like the CSV instead.",
        "I'm sorry for the delay; the export is attached.",
        "I apologize for the late reply. The export is attached.",
    ],
)
def test_ordinary_human_courtesy_passes_for_readers_who_are_not_averse(text):
    for tolerance in ("tolerant", "neutral"):
        result = lint_text(text, tolerance=tolerance)
        assert result["ok"], (tolerance, _enforced(result), result["relational"])


def test_filler_adverbs_are_a_likely_pattern_not_an_error():
    assert lint_text("Essentially, yes.", tolerance="tolerant")["ok"]
    assert _enforced(lint_text("Essentially, yes.", tolerance="neutral")) == ["filler-adverb"]


def test_overlapping_patterns_count_once():
    result = lint_text(CONTRASTIVE, tolerance="neutral")
    assert len([f for f in result["findings"] if f["rule"] == "contrastive-negation"]) == 2


@pytest.mark.parametrize(
    "text",
    [
        "It is not only fast, but also simple.",
        "Not only me but also my sister went.",
        "She was not only the first to arrive but the last to leave.",
    ],
)
def test_the_not_only_correlative_is_ordinary_english(text):
    """"not only X but also Y" is a correlative conjunction, not a machine tell.

    It was matched by `contrastive-negation` until `ductus` measured it against 350
    human-written texts: 19 documents implicated, zero machine-written spans matched.
    Advising a writer to remove it is bad advice, which is why the narrowing landed
    here and not only in the read side.
    """
    rules = {f["rule"] for f in lint_text(text, tolerance="averse")["findings"]}
    assert "contrastive-negation" not in rules, rules


@pytest.mark.parametrize("text", ["I'm so sorry for your loss.", "I owe you an apology for how I handled the review."])
def test_relational_messages_never_pass(text):
    result = lint_text(text, tolerance="tolerant")
    assert result["relational"] and not result["ok"]


@pytest.mark.parametrize(
    "text",
    ["I'm sorry, I can't make Friday.", "My apologies, I attached the wrong file.", "I apologize for any inconvenience."],
)
def test_routine_apologies_are_not_relational(text):
    assert lint_text(text, tolerance="tolerant")["relational"] is False


def test_recipient_blocklist_from_the_writing_card():
    store = Store(files={})
    store["people/ada"] = {
        "PROFILE.md": "---\nname: Ada\n---\n",
        "style.md": "---\nai_tolerance: averse\n---\n## Blocklist\n- \"circle back\" [source: operator]\n- synergy [source: operator]\n",
    }
    card = recipient_card(store["people/ada"])
    assert card == {"tolerance": "averse", "disclosure": None, "blocklist": ["circle back", "synergy"], "warnings": []}
    result = lint_text("Let's circle back on Friday.", tolerance=card["tolerance"], blocklist=card["blocklist"])
    assert _enforced(result) == ["recipient-blocklist"]


def test_a_recorded_tolerance_outside_the_vocabulary_degrades_with_a_warning(tmp_path):
    data = str(tmp_path)
    tools.new("person", "Ada Lovelace", data_dir=data)
    (tmp_path / "people" / "ada-lovelace" / "style.md").write_text("---\nai_tolerance: low\n---\n")
    result = tools.style_lint("The export is ready.", recipient="ada-lovelace", data_dir=data)
    assert result["tolerance"] == "unknown" and any("not one of" in w for w in result["warnings"])


def test_the_catalogue_is_a_seam():
    catalog = {
        "tolerance": {"neutral": {"enforce": ["E"], "em_dash_per_100w_max": 9, "contrastive_max": 9, "triads_max": 9}},
        "metrics": {"min_sentences_for_rhythm": 99, "sentence_len_cv_min": 0, "short_message_words": 0},
        "rules": [{"id": "house-word", "tier": "E", "message": "not in this house", "patterns": [r"\bsynergy\b"]}],
    }
    assert _enforced(lint_text("Pure synergy.", catalog=catalog)) == ["house-word"]
    assert lint_text("Great question!", catalog=catalog)["ok"], "the shipped catalogue is not consulted"


def test_an_unknown_explicit_tolerance_is_an_error():
    with pytest.raises(ValueError, match="tolerance"):
        lint_text("hello", tolerance="indifferent")


def test_recipient_blocklist_matches_whole_words_only():
    result = lint_text("Resolving against the base works.", tolerance="averse", blocklist=["aga"])
    assert _enforced(result) == []
    result = lint_text("aga, sounds good", tolerance="averse", blocklist=["aga"])
    assert _enforced(result) == ["recipient-blocklist"]
    result = lint_text("We must prikrutit' it.", tolerance="averse", blocklist=["prikrutit'"])
    assert _enforced(result) == ["recipient-blocklist"]


def test_style_lint_warns_about_a_link_by_default_and_refuses_it_for_a_rewriting_connector():
    draft = "The notes are at https://github.com/addaix/acquaint/issues/118 and example.com."
    warned = tools.style_lint(draft)
    assert warned["ok"] and "link-rewritten-by-connector" in warned["text"]
    assert [f["enforced"] for f in warned["findings"] if f["rule"] == "link-rewritten-by-connector"] == [False, False]
    refused = tools.style_lint(draft, via="gmail-connector")
    assert not refused["ok"] and "paste the link in Gmail" in refused["text"]
    assert "2 finding(s) to fix" in refused["summary"]


def test_a_draft_without_links_is_not_flagged_and_an_address_or_file_name_is_not_a_link():
    for draft in ("Name the place in words.", "Mail ada@example.com about main.py, e.g. v1.2."):
        result = tools.style_lint(draft, via="gmail-connector")
        assert not [f for f in result["findings"] if f["rule"] == "link-rewritten-by-connector"], draft


def test_a_via_that_does_not_rewrite_links_only_warns():
    result = tools.style_lint("see https://a.dev", via="direct")
    assert result["ok"] and not [f for f in result["findings"] if f["rule"] == "link-rewritten-by-connector"]
    assert "link warning" in tools.style_lint("see https://a.dev")["summary"]


@pytest.mark.parametrize("via", ["gmail", "outlook", "", "gmail connector!"])
def test_an_unknown_via_is_an_error_not_a_silent_downgrade(via):
    with pytest.raises(ValueError, match="via must be one of"):
        tools.style_lint("see https://a.dev", via=via)


def test_a_via_is_normalised():
    assert not tools.style_lint("https://a.dev", via=" Gmail_Connector ")["ok"]


@pytest.mark.parametrize("draft", ["See Example.com today", "zoom.us/j/123", "www.example.de", "ftp://x.org/f", "see (https://a.dev/x)."])
def test_links_the_first_version_missed_are_found(draft):
    assert tools.style_lint(draft, via="gmail-connector")["findings"]


@pytest.mark.parametrize("draft", ["logger.info(x)", "him.Me too", "main.py and v1.2"])
def test_code_and_sentence_breaks_are_not_links(draft):
    assert not [f for f in tools.style_lint(draft, via="gmail-connector")["findings"] if f["rule"] == "link-rewritten-by-connector"]


def test_the_span_does_not_swallow_trailing_punctuation():
    (f,) = [f for f in tools.style_lint("go to https://a.dev/x.", via=None)["findings"] if f["rule"] == "link-rewritten-by-connector"]
    assert f["excerpt"].endswith("x.") and f["span"][1] == len("go to https://a.dev/x")


def test_the_cli_exits_non_zero_for_a_link_with_via(tmp_path):
    import subprocess, sys, os

    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": os.pathsep.join(sys.path)}
    run = lambda *a: subprocess.run([sys.executable, "-m", "acquaint", "style-lint", *a], capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert run("see https://a.dev", "--via", "gmail-connector").returncode != 0
    assert run("see https://a.dev").returncode == 0
