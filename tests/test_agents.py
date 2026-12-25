"""Tests for the two subagents, the cache and the human checkpoint.

Every test here runs offline with ``ScriptedClient``, so the suite needs no
API key, costs nothing, and can reproduce failures a real model would only
produce occasionally: an empty rewrite, invalid JSON, a dropped deadline.
"""

from __future__ import annotations

import json

import pytest

from agents.client import CachingClient, Completion, ScriptedClient, UsageTracker
from agents.fact_checker import FactChecker, extract_figures
from agents.pipeline import Approval, Pipeline, ReleaseRefused, approve, reject
from agents.rewriter import Rewriter
from mcp_server.segmentation import Section

HARD = (
    "Notwithstanding the provisions of the preceding paragraph, an applicant "
    "who has been notified of a determination adverse to their interests may, "
    "within a period not exceeding 28 days from the date of such notification, "
    "submit representations in writing."
)
PLAIN = (
    "We have refused your application. If you disagree, you can write to us. "
    "You must write within 28 days of the date on this letter."
)

DOC = f"# Decision\n\n{HARD}\n"

FAITHFUL = json.dumps({"verdict": "faithful", "issues": []})


def section(text: str = HARD, sid: str = "s001") -> Section:
    return Section(id=sid, title=None, text=text, start=0, end=len(text),
                   words=len(text.split()), part=1, of_parts=1)


# --------------------------------------------------------------------------
# Rewriter
# --------------------------------------------------------------------------

def test_rewriter_returns_a_measured_result():
    rewriter = Rewriter(ScriptedClient([PLAIN]))
    result = rewriter.rewrite(section(), "en")
    assert result.rewrite == PLAIN
    assert result.easier
    assert result.reading_ease_after > result.reading_ease_before


def test_rewriter_strips_a_code_fence():
    rewriter = Rewriter(ScriptedClient([f"```\n{PLAIN}\n```"]))
    assert rewriter.rewrite(section(), "en").rewrite == PLAIN


def test_rewriter_strips_an_announcing_line():
    rewriter = Rewriter(ScriptedClient([f"Here is the rewritten passage:\n\n{PLAIN}"]))
    assert rewriter.rewrite(section(), "en").rewrite == PLAIN


def test_an_empty_rewrite_raises_instead_of_dropping_the_passage():
    rewriter = Rewriter(ScriptedClient(["   \n  "]))
    with pytest.raises(ValueError, match="returned nothing"):
        rewriter.rewrite(section(), "en")


def test_the_rewriter_is_told_not_to_change_the_meaning_first():
    client = ScriptedClient([PLAIN])
    Rewriter(client).rewrite(section(), "en")
    prompt = client.calls[0]["user"]
    assert prompt.index("Do not change the meaning") < prompt.index("short sentences")


# --------------------------------------------------------------------------
# Figures: the deterministic half of the fact checker
# --------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("You have 28 days.", {"28"}),
    ("The amount is 1 250,50 \u20ac.", {"1250.5"}),
    ("The amount is 1,250.50 EUR.", {"1250.5"}),
    ("A rate of 15 %.", {"15%"}),
    ("Before 03/04/2026.", {"03/04/2026"}),
    ("No figures at all.", set()),
])
def test_figure_extraction(text, expected):
    assert extract_figures(text) == expected


def test_french_and_english_amounts_compare_equal():
    assert extract_figures("1 250,50") == extract_figures("1,250.50")


def test_a_dropped_deadline_is_caught_without_the_model():
    """The model says "faithful"; Python disagrees, and Python wins."""
    checker = FactChecker(ScriptedClient([FAITHFUL]))
    result = checker.check(
        "s001", "You must reply within 28 days.", "You must reply soon.", "en"
    )
    assert result.verdict == "changed"
    assert result.blocks_release
    dropped = [i for i in result.issues if i.type == "dropped"]
    assert dropped and dropped[0].source == "python"
    assert dropped[0].severity == "high"


def test_an_invented_figure_is_caught_without_the_model():
    checker = FactChecker(ScriptedClient([FAITHFUL]))
    result = checker.check("s001", "You must reply soon.", "You have 30 days.", "en")
    added = [i for i in result.issues if i.type == "added"]
    assert added and added[0].source == "python"


# --------------------------------------------------------------------------
# Fact checker: the model half
# --------------------------------------------------------------------------

def test_a_faithful_rewrite_is_reported_as_faithful():
    checker = FactChecker(ScriptedClient([FAITHFUL]))
    result = checker.check("s001", HARD, PLAIN, "en")
    assert result.verdict == "faithful"
    assert not result.blocks_release


def test_a_reported_meaning_change_blocks_release():
    answer = json.dumps({
        "verdict": "changed",
        "issues": [{
            "type": "added", "severity": "high",
            "original": None, "rewrite": "appeal to the tribunal",
            "explanation": "the original offered written representations, not an appeal",
        }],
    })
    result = FactChecker(ScriptedClient([answer])).check("s001", HARD, PLAIN, "en")
    assert result.verdict == "changed"
    assert result.blocks_release


def test_a_low_severity_issue_does_not_block():
    answer = json.dumps({
        "verdict": "changed",
        "issues": [{"type": "dropped", "severity": "low", "original": "such",
                    "rewrite": None, "explanation": "a filler word was dropped"}],
    })
    result = FactChecker(ScriptedClient([answer])).check("s001", "such text", "text", "en")
    assert result.verdict == "changed"
    assert not result.blocks_release


def test_json_inside_a_fence_is_still_read():
    result = FactChecker(ScriptedClient([f"```json\n{FAITHFUL}\n```"])).check(
        "s001", HARD, PLAIN, "en")
    assert result.verdict == "faithful"


def test_json_with_surrounding_chatter_is_still_read():
    result = FactChecker(ScriptedClient([f"Sure! {FAITHFUL} Hope that helps."])).check(
        "s001", HARD, PLAIN, "en")
    assert result.verdict == "faithful"


def test_an_unreadable_answer_fails_closed():
    """An answer that cannot be parsed must never count as faithful."""
    result = FactChecker(ScriptedClient(["I could not compare these."])).check(
        "s001", HARD, PLAIN, "en")
    assert result.verdict == "unparseable"
    assert result.blocks_release


def test_an_unknown_severity_is_treated_as_high():
    answer = json.dumps({"verdict": "changed", "issues": [
        {"type": "added", "severity": "banana", "explanation": "?"}]})
    result = FactChecker(ScriptedClient([answer])).check("s001", HARD, PLAIN, "en")
    assert result.issues[0].severity == "high"


def test_the_fact_checker_is_not_told_who_wrote_the_rewrite():
    client = ScriptedClient([FAITHFUL])
    FactChecker(client).check("s001", HARD, PLAIN, "en")
    prompt = (client.calls[0]["system"] + client.calls[0]["user"]).lower()
    assert "you wrote" not in prompt and "your rewrite" not in prompt


# --------------------------------------------------------------------------
# Cache and usage
# --------------------------------------------------------------------------

def test_the_cache_avoids_a_second_call(tmp_path):
    inner = ScriptedClient([PLAIN])
    cached = CachingClient(inner, cache_dir=tmp_path)
    first = cached.complete(system="s", user="u")
    second = cached.complete(system="s", user="u")
    assert first.text == second.text == PLAIN
    assert not first.from_cache and second.from_cache
    assert len(inner.calls) == 1


def test_a_changed_prompt_is_a_cache_miss(tmp_path):
    inner = ScriptedClient([PLAIN, "something else"])
    cached = CachingClient(inner, cache_dir=tmp_path)
    cached.complete(system="s", user="u")
    cached.complete(system="s", user="different")
    assert len(inner.calls) == 2


def test_cached_calls_are_not_billed():
    tracker = UsageTracker()
    tracker.record(Completion("x", "m", 100, 50, from_cache=False))
    tracker.record(Completion("x", "m", 100, 50, from_cache=True))
    summary = tracker.summary()
    assert summary["calls"] == 2
    assert summary["billed_calls"] == 1
    assert summary["total_tokens"] == 150


def test_cost_is_unknown_rather_than_guessed():
    tracker = UsageTracker()
    tracker.record(Completion("x", "some-model", 1000, 500))
    assert tracker.cost_usd(pricing={}) is None
    assert tracker.summary()["cost_usd"] is None


def test_cost_is_computed_when_a_price_is_known():
    tracker = UsageTracker()
    tracker.record(Completion("x", "m", 1_000_000, 1_000_000))
    pricing = {"m": {"input_usd_per_mtok": 1.0, "output_usd_per_mtok": 5.0}}
    assert tracker.cost_usd(pricing=pricing) == 6.0


# --------------------------------------------------------------------------
# R6: the human checkpoint
# --------------------------------------------------------------------------

def pipeline(answers, tmp_path):
    return Pipeline(ScriptedClient(answers), output_dir=tmp_path)


def test_propose_writes_to_the_pending_queue_and_releases_nothing(tmp_path):
    pipe = pipeline([PLAIN, FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    assert (tmp_path / "pending" / "doc1.json").is_file()
    assert not (tmp_path / "released").exists()
    assert not document.blocked


def test_release_without_an_approval_is_refused(tmp_path):
    pipe = pipeline([PLAIN, FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    with pytest.raises(ReleaseRefused):
        pipe.release(document, None)          # type: ignore[arg-type]
    with pytest.raises(ReleaseRefused):
        pipe.release(document, "yes please")  # type: ignore[arg-type]


def test_release_with_a_rejection_is_refused(tmp_path):
    pipe = pipeline([PLAIN, FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    with pytest.raises(ReleaseRefused, match="did not approve"):
        pipe.release(document, reject(document, "Djeneba Diallo"))


def test_an_approval_for_another_document_is_refused(tmp_path):
    pipe = pipeline([PLAIN, FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    other = Approval(document_id="doc2", approved_by="Djeneba Diallo", decision="approve")
    with pytest.raises(ReleaseRefused, match="approval is for"):
        pipe.release(document, other)


def test_an_approval_must_name_a_person(tmp_path):
    """An anonymous approval is no approval: R6 asks who took the decision."""
    pipe = pipeline([PLAIN, FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    with pytest.raises(ValueError, match="must name the person"):
        approve(document, "   ")
    with pytest.raises(ValueError, match="must name the person"):
        reject(document, "")


def test_an_approved_document_is_released(tmp_path):
    pipe = pipeline([PLAIN, FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    path = pipe.release(document, approve(document, "Djeneba Diallo"))
    assert path.is_file()
    assert PLAIN in path.read_text(encoding="utf-8")
    record = json.loads(
        (tmp_path / "released" / "doc1.approval.json").read_text(encoding="utf-8"))
    assert record["approval"]["approved_by"] == "Djeneba Diallo"


def test_a_blocked_document_needs_an_explicit_override(tmp_path):
    """The fact checker found a high-severity issue."""
    changed = json.dumps({"verdict": "changed", "issues": [
        {"type": "added", "severity": "high", "explanation": "invented a tribunal"}]})
    pipe = pipeline([PLAIN, changed], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    assert document.blocked

    with pytest.raises(ReleaseRefused, match="override_block"):
        pipe.release(document, approve(document, "Djeneba Diallo"))

    path = pipe.release(
        document,
        approve(document, "Djeneba Diallo", override_block=True, note="checked by hand"),
    )
    assert path.is_file()


def test_a_failed_section_keeps_the_original_and_blocks(tmp_path):
    pipe = pipeline(["", FAITHFUL], tmp_path)
    document = pipe.propose("doc1", DOC, "en")
    assert document.blocked
    assert document.outcomes[0].failed
    assert HARD in document.rewritten_text   # the passage is never dropped


def test_the_review_summary_shows_the_reviewer_what_to_decide(tmp_path):
    changed = json.dumps({"verdict": "changed", "issues": [
        {"type": "added", "severity": "high",
         "explanation": "the rewrite mentions a tribunal the original does not"}]})
    pipe = pipeline([PLAIN, changed], tmp_path)
    summary = pipe.propose("doc1", DOC, "en").review_summary()
    assert "BLOCKED" in summary
    assert "tribunal" in summary
    assert "Reading ease" in summary
    assert "cannot be released without an explicit override" in summary


# --------------------------------------------------------------------------
# The command-line entry point
# --------------------------------------------------------------------------

def test_cli_offline_run_releases_only_with_a_name(tmp_path, capsys):
    from agents.run import main

    doc = tmp_path / "letter.txt"
    doc.write_text("# Decision\n\n" + HARD + "\n", encoding="utf-8")
    out = tmp_path / "out"

    code = main([str(doc), "--lang", "en", "--offline", "--out", str(out),
                 "--yes", "Djeneba Diallo"])
    assert code == 0
    assert (out / "released" / "letter.txt").is_file()
    assert "HUMAN CHECKPOINT" in capsys.readouterr().out


def test_cli_offline_echoes_the_passage_so_no_figure_is_lost(tmp_path):
    """The offline stand-in must not invent a meaning change."""
    from agents.run import main

    doc = tmp_path / "letter.txt"
    doc.write_text("# Decision\n\n" + HARD + "\n", encoding="utf-8")
    out = tmp_path / "out"
    main([str(doc), "--lang", "en", "--offline", "--out", str(out),
          "--yes", "Djeneba Diallo"])

    proposal = json.loads((out / "pending" / "letter.json").read_text(encoding="utf-8"))
    assert proposal["blocked"] is False
    assert "28" in (out / "released" / "letter.txt").read_text(encoding="utf-8")


def test_cli_without_a_name_and_without_a_terminal_releases_nothing(tmp_path):
    from agents.run import main

    doc = tmp_path / "letter.txt"
    doc.write_text("# Decision\n\n" + HARD + "\n", encoding="utf-8")
    out = tmp_path / "out"
    assert main([str(doc), "--lang", "en", "--offline", "--out", str(out)]) == 0
    assert not (out / "released").exists()
