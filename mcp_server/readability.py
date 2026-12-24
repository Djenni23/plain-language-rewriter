"""Readability measures for French and English texts.

Every formula implemented here comes from a published source, and the source is
named in the docstring of the function that implements it. No formula in this
module was invented for this project.

English
    Flesch Reading Ease          Flesch (1948)
    Flesch-Kincaid Grade Level   Kincaid, Fishburne, Rogers and Chissom (1975)
    Gunning Fog Index            Gunning (1952)

French
    Kandel-Moles Reading Ease    Kandel and Moles (1958), the French adaptation
                                 of the Flesch Reading Ease formula

Both languages
    LIX                          Bjornsson (1968). LIX does not use syllables,
                                 so it is the only score in this module that is
                                 directly comparable between French and English.

Full bibliographic details are in ``report/references.bib``.

Syllable counting is heuristic, not lexicon-based. The limitations section of
the report states the measured error rate of both counters on the gold
standards in ``tests/``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict
from typing import Literal

Language = Literal["fr", "en"]

__all__ = [
    "Language",
    "ReadabilityReport",
    "count_syllables",
    "count_syllables_en",
    "count_syllables_fr",
    "split_sentences",
    "split_words",
    "readability",
]

# --------------------------------------------------------------------------
# Tokenisation
# --------------------------------------------------------------------------

# Abbreviations whose full stop does not end a sentence. Keeping this list short
# and explicit is deliberate: a long list is harder to justify than a measured
# error rate.
_ABBREVIATIONS = {
    "fr": {
        "m", "mm", "mme", "mmes", "mlle", "dr", "pr", "art", "al", "cf", "ex",
        "p", "pp", "fig", "no", "nos", "tel", "env", "etc", "av", "bd", "st",
        "ste", "vol", "chap", "min", "max", "ref",
    },
    "en": {
        "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "no", "nos", "art",
        "al", "cf", "eg", "ie", "etc", "fig", "p", "pp", "vol", "chap", "dept",
        "approx", "min", "max", "ref", "inc", "ltd",
    },
}

_SENTENCE_END = re.compile(r"([.!?\u2026]+)([\"'\u00bb\u201d\)\]]*)(\s+|$)")
_WORD = re.compile(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*", re.UNICODE)


def split_sentences(text: str, lang: Language = "en") -> list[str]:
    """Split ``text`` into sentences.

    A full stop does not end a sentence when it follows a known abbreviation
    (see ``_ABBREVIATIONS``), a single capital letter (an initial such as
    "J. Dupont"), or a digit (an ordinal, or a numbered article such as
    "article 3."). A line break always ends a sentence, because administrative
    documents use lists whose items carry no final punctuation.
    """
    abbrevs = _ABBREVIATIONS.get(lang, _ABBREVIATIONS["en"])
    sentences: list[str] = []

    for block in re.split(r"\n", text):
        block = block.strip()
        if not block:
            continue
        start = 0
        for match in _SENTENCE_END.finditer(block):
            head = block[start:match.end(2)].strip()
            if not head:
                continue
            # Look at the token immediately before the punctuation.
            before = block[start:match.start(1)]
            tokens = _WORD.findall(before)
            token = tokens[-1].lower() if tokens else ""
            if match.group(1) == ".":
                if token in abbrevs:
                    continue
                if len(token) == 1 and token.isalpha():
                    continue
                # "1." or "IV." opening a line is a list marker, not a
                # sentence. A full stop after a digit anywhere else does end a
                # sentence: "...within 28 days. You may appeal." A decimal
                # point cannot reach this branch, because the pattern requires
                # whitespace or the end of the block after the full stop.
                if not before.strip(" \t):-").strip():
                    continue
                if re.fullmatch(r"[\s(\[]*(?:\d+|[IVXLC]+)", before):
                    continue
            sentences.append(head)
            start = match.end()
        tail = block[start:].strip()
        if tail:
            sentences.append(tail)

    return sentences


def split_words(text: str) -> list[str]:
    """Return the word tokens of ``text``.

    Numbers are not words: "15 days" counts as one word. Hyphenated and
    apostrophised forms ("peut-etre", "l'article") count as one word, which is
    the convention Kandel and Moles use for French.
    """
    return _WORD.findall(text)


# --------------------------------------------------------------------------
# Syllable counting
# --------------------------------------------------------------------------

_VOWELS_EN = set("aeiouy")
_VOWELS_FR = set(
    "aeiouy"
    "\u00e0\u00e2\u00e4"          # a-grave, a-circumflex, a-diaeresis
    "\u00e9\u00e8\u00ea\u00eb"    # e-acute, e-grave, e-circumflex, e-diaeresis
    "\u00ee\u00ef"                # i-circumflex, i-diaeresis
    "\u00f4\u00f6"                # o-circumflex, o-diaeresis
    "\u00f9\u00fb\u00fc"          # u-grave, u-circumflex, u-diaeresis
    "\u00ff"                      # y-diaeresis
)


def _letters_only(word: str) -> str:
    return "".join(ch for ch in word.lower() if ch.isalpha())


def _vowel_groups(word: str, vowels: set[str]) -> int:
    """Count maximal runs of vowel letters."""
    count = 0
    previous_was_vowel = False
    for ch in word:
        is_vowel = ch in vowels
        if is_vowel and not previous_was_vowel:
            count += 1
        previous_was_vowel = is_vowel
    return count


def count_syllables_en(word: str) -> int:
    """Count the syllables of an English word with the classic vowel-group rule.

    The rule counts runs of vowel letters, then removes a final silent "e" and
    the silent "e" of a regular past tense in "-ed". It over-counts words whose
    spelling hides a diphthong ("queue") and under-counts some words in "-ion".
    """
    w = _letters_only(word)
    if not w:
        return 0
    if len(w) <= 3:
        return 1

    syllables = _vowel_groups(w, _VOWELS_EN)

    # Regular past tense: "walked" is one syllable, "wanted" is two. The "-ed"
    # is not silent after a syllabic "-le": "entitled" and "handled" keep three
    # and two syllables, while "called" and "filed" keep one.
    syllabic_le = (
        len(w) > 4
        and w.endswith("led")
        and w[-4] not in _VOWELS_EN
        and w[-4] != "l"
    )
    if (
        w.endswith("ed")
        and len(w) > 3
        and w[-3] not in "dt"
        and w[-3] not in _VOWELS_EN
        and not syllabic_le
    ):
        syllables -= 1
    # Silent final "e": "make" has one syllable, but "table" keeps its "-le".
    elif w.endswith("e") and not w.endswith(("le", "ee", "ye", "oe", "ie")):
        syllables -= 1

    return max(1, syllables)


def count_syllables_fr(word: str) -> int:
    """Count the syllables of a French word as it is spoken.

    The counter works on vowel groups and then removes the mute endings "-e"
    and "-es". It deliberately does not try to detect the mute "-ent" of a
    third-person plural verb: "ils parlent" (two syllables) and "comment"
    (two syllables) cannot be told apart without a lexicon, so the counter
    over-counts the first. That error is measured in the test suite and
    reported in the limitations section rather than hidden behind a longer
    list of special cases.
    """
    w = _letters_only(unicodedata.normalize("NFC", word))
    if not w:
        return 0

    syllables = _vowel_groups(w, _VOWELS_FR)

    # Mute final "e" / "es": "porte" and "portes" are both one syllable.
    if len(w) > 2:
        if w.endswith("es") and w[-3] not in _VOWELS_FR:
            syllables -= 1
        elif w.endswith("e") and w[-2] not in _VOWELS_FR:
            syllables -= 1

    return max(1, syllables)


def count_syllables(word: str, lang: Language) -> int:
    """Dispatch to the syllable counter of ``lang``."""
    return count_syllables_fr(word) if lang == "fr" else count_syllables_en(word)


# --------------------------------------------------------------------------
# Scores
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ReadabilityReport:
    """All readability figures computed for one text."""

    language: Language
    sentences: int
    words: int
    syllables: int
    long_words: int            # strictly more than six characters (LIX)
    complex_words: int         # three syllables or more (Gunning Fog)
    words_per_sentence: float
    syllables_per_word: float
    reading_ease: float        # Flesch (en) or Kandel-Moles (fr)
    grade_level: float | None  # Flesch-Kincaid, English only
    gunning_fog: float | None  # English only
    lix: float                 # comparable between the two languages

    def as_dict(self) -> dict:
        return asdict(self)


def readability(text: str, lang: Language) -> ReadabilityReport:
    """Compute every readability figure this project uses for ``text``.

    Raises ``ValueError`` when the text holds no word, because every formula
    below divides by the number of words. Returning zeros instead would put a
    meaningless "0" in the evaluation table.
    """
    if lang not in ("fr", "en"):
        raise ValueError(f"language must be 'fr' or 'en', got {lang!r}")

    sentences = split_sentences(text, lang)
    words = split_words(text)

    if not words:
        raise ValueError("the text contains no word, so no score can be computed")

    # A text with no final punctuation is still one sentence.
    n_sentences = max(1, len(sentences))
    n_words = len(words)

    syllable_counts = [count_syllables(w, lang) for w in words]
    n_syllables = sum(syllable_counts)
    n_long = sum(1 for w in words if len(w) > 6)
    n_complex = sum(1 for c in syllable_counts if c >= 3)

    asl = n_words / n_sentences   # average sentence length
    asw = n_syllables / n_words   # average syllables per word

    if lang == "en":
        # Flesch (1948), Journal of Applied Psychology 32(3), 221-233.
        ease = 206.835 - 1.015 * asl - 84.6 * asw
        # Kincaid et al. (1975), Research Branch Report 8-75.
        grade = 0.39 * asl + 11.8 * asw - 15.59
        # Gunning (1952), The Technique of Clear Writing.
        fog = 0.4 * (asl + 100.0 * n_complex / n_words)
    else:
        # Kandel and Moles (1958), the French adaptation of Flesch.
        ease = 207.0 - 1.015 * asl - 73.6 * asw
        grade = None
        fog = None

    # Bjornsson (1968). Defined identically for every language.
    lix = asl + 100.0 * n_long / n_words

    return ReadabilityReport(
        language=lang,
        sentences=n_sentences,
        words=n_words,
        syllables=n_syllables,
        long_words=n_long,
        complex_words=n_complex,
        words_per_sentence=round(asl, 3),
        syllables_per_word=round(asw, 3),
        reading_ease=round(ease, 2),
        grade_level=round(grade, 2) if grade is not None else None,
        gunning_fog=round(fog, 2) if fog is not None else None,
        lix=round(lix, 2),
    )
