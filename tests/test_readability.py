"""Tests for the readability measures.

Two kinds of test live here:

* behavioural tests, which pin down what the tokenisers must do;
* a measurement of the syllable counters against a hand-built gold standard.

The second kind does not assert that the counters are perfect. They are not,
and claiming otherwise in the report would be a fabricated result. It asserts a
floor, and it prints every word it gets wrong so that the error analysis in the
report can quote real examples.
"""

from __future__ import annotations

import pytest

from mcp_server.readability import (
    count_syllables_en,
    count_syllables_fr,
    readability,
    split_sentences,
    split_words,
)

# --------------------------------------------------------------------------
# Gold standards
# --------------------------------------------------------------------------
# Counted by hand, as the words are pronounced. French words carry their
# accents, because the accent decides whether a final "e" is mute: "securite"
# and "securite" with its accents are not the same word for the counter.

GOLD_EN: list[tuple[str, int]] = [
    ("the", 1), ("and", 1), ("make", 1), ("walked", 1),
    ("wanted", 2),           # want-ed
    ("little", 2), ("table", 2), ("people", 2), ("because", 2), ("before", 2),
    ("decision", 3),         # de-ci-sion
    ("provided", 3),         # pro-vi-ded
    ("benefit", 3), ("payment", 2),
    ("evidence", 3),         # ev-i-dence
    ("entitled", 3),         # en-ti-tled
    ("application", 4),      # ap-pli-ca-tion
    ("information", 4),      # in-for-ma-tion
    ("eligibility", 6),      # e-li-gi-bil-i-ty
    ("readability", 5),      # read-a-bil-i-ty
    ("notification", 5),     # no-ti-fi-ca-tion
    ("circumstances", 4),    # cir-cum-stanc-es
    ("responsible", 4),      # re-spon-si-ble
    ("appeal", 2), ("review", 2), ("within", 2),
    ("period", 3),           # pe-ri-od
    ("written", 2),
    ("council", 2),          # coun-cil
    ("housing", 2), ("income", 2),
    ("allowance", 3),        # al-low-ance
    ("assessment", 3),       # as-sess-ment
    ("determine", 3),
    ("required", 2),         # re-quired
    ("submit", 2), ("receive", 2),
    ("tribunal", 3),
    ("authority", 4),        # au-thor-i-ty
    ("regulation", 4),       # reg-u-la-tion
]

GOLD_FR: list[tuple[str, int]] = [
    ("le", 1), ("vous", 1),
    ("porte", 1),                        # the final e is mute
    ("portes", 1),
    ("demande", 2),                      # de-mande
    ("dossier", 2),                      # dos-sier
    ("document", 3),                     # do-cu-ment
    ("comment", 2), ("beaucoup", 2),
    ("s\u00e9curit\u00e9", 4),           # se-cu-ri-te
    ("administration", 5),               # ad-mi-nis-tra-tion
    ("\u00e9tablissement", 5),           # e-ta-blis-se-ment
    ("logement", 3),                     # lo-ge-ment
    ("allocation", 4),                   # al-lo-ca-tion
    ("ressources", 2),                   # res-sources
    ("justificatif", 5),                 # jus-ti-fi-ca-tif
    ("b\u00e9n\u00e9ficiaire", 4),       # be-ne-fi-ciaire
    ("d\u00e9cision", 3),                # de-ci-sion
    ("notification", 5),                 # no-ti-fi-ca-tion
    ("recours", 2), ("d\u00e9lai", 2),
    ("conditions", 3),                   # con-di-tions
    ("pr\u00e9fecture", 3),              # pre-fec-ture
    ("formulaire", 3),                   # for-mu-laire
    ("identit\u00e9", 4),                # i-den-ti-te
    ("domicile", 3),                     # do-mi-cile
    ("attestation", 4),                  # at-tes-ta-tion
    ("versement", 3),                    # ver-se-ment
    ("montant", 2), ("plafond", 2), ("imp\u00f4t", 2),
    ("revenu", 3),                       # re-ve-nu
    ("famille", 2),                      # fa-mille
    ("enfant", 2),
    ("travail", 2),                      # tra-vail
    ("employeur", 3),                    # em-plo-yeur
    ("contrat", 2),
    ("signature", 3),                    # si-gna-ture
    ("obligatoire", 4),                  # o-bli-ga-toire
    ("renseignement", 4),                # ren-sei-gne-ment
]

# Floors set after the first measurement, as a guard against regressions. They
# are deliberately below 100%: a heuristic counter without a pronunciation
# lexicon cannot reach it. The measured figure is 97.5% in both languages, and
# in both languages the single remaining error is a vowel hiatus, where two
# adjacent vowel letters are pronounced as two syllables but the counter reads
# them as one group: "period" (pe-ri-od) and "employeur" (em-plo-yeur).
MIN_ACCURACY_EN = 0.95
MIN_ACCURACY_FR = 0.95


def _accuracy(counter, gold) -> tuple[float, list[str]]:
    misses = []
    for word, expected in gold:
        got = counter(word)
        if got != expected:
            misses.append(f"{word}: counted {got}, should be {expected}")
    return (len(gold) - len(misses)) / len(gold), misses


def test_syllable_accuracy_en(capsys):
    accuracy, misses = _accuracy(count_syllables_en, GOLD_EN)
    with capsys.disabled():
        print(f"\n  English syllable accuracy: {accuracy:.1%} on {len(GOLD_EN)} words")
        for miss in misses:
            print(f"    miss: {miss}")
    assert accuracy >= MIN_ACCURACY_EN


def test_syllable_accuracy_fr(capsys):
    accuracy, misses = _accuracy(count_syllables_fr, GOLD_FR)
    with capsys.disabled():
        print(f"\n  French syllable accuracy: {accuracy:.1%} on {len(GOLD_FR)} words")
        for miss in misses:
            print(f"    miss: {miss}")
    assert accuracy >= MIN_ACCURACY_FR


def test_unaccented_french_is_counted_differently():
    """An accent decides whether a final "e" is mute.

    French text that has lost its accents, as scanned text often has, is
    counted wrongly. The pipeline therefore must not strip accents, and the
    report states this as a known limitation.
    """
    assert count_syllables_fr("s\u00e9curit\u00e9") == 4
    assert count_syllables_fr("securite") == 3


# --------------------------------------------------------------------------
# Tokenisation
# --------------------------------------------------------------------------

def test_abbreviations_do_not_end_a_sentence():
    text = "Dr. Smith signed it. The claim was refused."
    assert split_sentences(text, "en") == [
        "Dr. Smith signed it.",
        "The claim was refused.",
    ]


def test_french_abbreviations():
    text = "M. Dupont a d\u00e9pos\u00e9 sa demande. Elle a \u00e9t\u00e9 refus\u00e9e."
    assert split_sentences(text, "fr") == [
        "M. Dupont a d\u00e9pos\u00e9 sa demande.",
        "Elle a \u00e9t\u00e9 refus\u00e9e.",
    ]


def test_full_stop_after_a_number_ends_a_sentence():
    text = "You must reply within 28 days. We will then write to you."
    assert len(split_sentences(text, "en")) == 2


def test_list_marker_is_not_a_sentence():
    text = "1. Fill in the form\n2. Send it to us"
    assert split_sentences(text, "en") == ["1. Fill in the form", "2. Send it to us"]


def test_a_line_break_ends_a_sentence():
    text = "First item\nSecond item"
    assert len(split_sentences(text, "en")) == 2


def test_words_exclude_numbers_and_keep_clitics():
    assert split_words("You have 28 days to reply.") == ["You", "have", "days", "to", "reply"]
    assert split_words("l'article peut-\u00eatre") == ["l'article", "peut-\u00eatre"]


# --------------------------------------------------------------------------
# Scores
# --------------------------------------------------------------------------

def test_plain_text_scores_as_easier_than_administrative_text():
    hard = (
        "Notwithstanding the provisions of the preceding paragraph, an applicant who has "
        "been notified of a determination adverse to their interests may, within a period "
        "not exceeding twenty-eight days from the date of such notification, submit "
        "representations in writing."
    )
    easy = "We have refused your claim. You can ask us to look at it again. You have 28 days."

    assert readability(easy, "en").reading_ease > readability(hard, "en").reading_ease
    assert readability(easy, "en").lix < readability(hard, "en").lix
    assert readability(easy, "en").grade_level < readability(hard, "en").grade_level


def test_french_uses_the_kandel_moles_constants():
    """One sentence, one word, one syllable: ease = 207 - 1.015 - 73.6."""
    report = readability("Oui.", "fr")
    assert report.words == 1
    assert report.syllables == 1
    assert report.reading_ease == pytest.approx(207.0 - 1.015 - 73.6, abs=0.01)


def test_english_uses_the_flesch_constants():
    report = readability("Yes.", "en")
    assert report.reading_ease == pytest.approx(206.835 - 1.015 - 84.6, abs=0.01)


def test_french_has_no_grade_level():
    """Flesch-Kincaid and Gunning Fog were fitted on English only."""
    report = readability("Vous devez r\u00e9pondre.", "fr")
    assert report.grade_level is None
    assert report.gunning_fog is None


def test_lix_is_available_in_both_languages():
    assert readability("Vous devez r\u00e9pondre.", "fr").lix > 0
    assert readability("You must reply.", "en").lix > 0


def test_empty_text_raises():
    with pytest.raises(ValueError):
        readability("   \n  ", "en")


def test_unknown_language_raises():
    with pytest.raises(ValueError):
        readability("Hallo Welt.", "de")


def test_text_without_final_punctuation_is_one_sentence():
    assert readability("you must reply to us", "en").sentences == 1
