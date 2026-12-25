"""Tests for the plain-language rule checks."""

from __future__ import annotations

import pytest

from mcp_server.rules import LONG_SENTENCE_WORDS, check_rules


def rules_found(text: str, lang: str) -> set[str]:
    return {finding.rule for finding in check_rules(text, lang)}


# --------------------------------------------------------------------------
# Each rule fires on a clear case
# --------------------------------------------------------------------------

def test_long_sentence_is_flagged():
    sentence = " ".join(["word"] * (LONG_SENTENCE_WORDS + 5)) + "."
    assert "long_sentence" in rules_found(sentence, "en")


def test_a_sentence_at_the_threshold_is_not_flagged():
    sentence = " ".join(["word"] * LONG_SENTENCE_WORDS) + "."
    assert "long_sentence" not in rules_found(sentence, "en")


def test_english_jargon_is_flagged_with_a_suggestion():
    findings = [f for f in check_rules("Notwithstanding the rule, you may apply.", "en")
                if f.rule == "jargon"]
    assert findings
    assert findings[0].suggestion == "despite"


def test_french_jargon_is_flagged_with_a_suggestion():
    findings = [f for f in check_rules("Nonobstant la r\u00e8gle, vous pouvez agir.", "fr")
                if f.rule == "jargon"]
    assert findings
    assert findings[0].suggestion == "malgr\u00e9"


def test_passive_voice_english():
    assert "passive_voice" in rules_found("The claim was refused by the office.", "en")


def test_passive_voice_french():
    assert "passive_voice" in rules_found("La demande a \u00e9t\u00e9 rejet\u00e9e.", "fr")


def test_nominalisation_english():
    assert "nominalisation" in rules_found("You must make an application.", "en")


def test_nominalisation_french_covers_the_sion_ending():
    """"transmission" ends in -sion, not -tion."""
    text = "Vous devez proc\u00e9der \u00e0 la transmission des pi\u00e8ces."
    assert "nominalisation" in rules_found(text, "fr")


def test_impersonal_english():
    assert "impersonal" in rules_found("It is necessary to send the form.", "en")


def test_impersonal_french():
    assert "impersonal" in rules_found("Il convient de renvoyer le formulaire.", "fr")


def test_long_word_is_flagged():
    assert "long_word" in rules_found("Les pi\u00e8ces justificatives sont requises.", "fr")


# --------------------------------------------------------------------------
# The checker must stay quiet on text that is already plain
# --------------------------------------------------------------------------

PLAIN_EN = (
    "We have refused your claim. Your income is above the limit. "
    "You can ask us to look at it again. Write to us within 28 days."
)
PLAIN_FR = (
    "Nous avons refus\u00e9 votre demande. Vos revenus d\u00e9passent le plafond. "
    "Vous pouvez nous demander de la r\u00e9examiner. \u00c9crivez-nous sous 28 jours."
)


def test_no_false_alarm_on_plain_english():
    assert check_rules(PLAIN_EN, "en") == []


def test_no_false_alarm_on_plain_french():
    assert check_rules(PLAIN_FR, "fr") == []


# --------------------------------------------------------------------------
# Shape of the output
# --------------------------------------------------------------------------

def test_findings_are_sorted_by_position():
    text = (
        "Notwithstanding the rule, it is necessary to make an application "
        "prior to the deadline, and the form was signed by the applicant."
    )
    findings = check_rules(text, "en")
    assert [f.start for f in findings] == sorted(f.start for f in findings)


def test_offsets_point_at_the_excerpt():
    text = "Notwithstanding the rule, you may apply."
    for finding in check_rules(text, "en"):
        if finding.rule == "jargon":
            assert text[finding.start:finding.end] == finding.excerpt


def test_findings_serialise_to_plain_dicts():
    finding = check_rules("Notwithstanding the rule, you may apply.", "en")[0]
    data = finding.as_dict()
    assert set(data) == {"rule", "message", "excerpt", "start", "end", "suggestion"}


def test_unknown_language_raises():
    with pytest.raises(ValueError):
        check_rules("Hallo Welt.", "de")


def test_empty_text_is_not_an_error():
    assert check_rules("", "en") == []
