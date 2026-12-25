"""Plain-language rule checks for French and English administrative prose.

These checks are deterministic. They are computed in the MCP server and never
by the model, for the same reason the readability scores are: a number or a
rule violation that the model produced itself cannot be used to judge the
model's own output.

The rules follow two public plain-language standards:

* English: the UK Government Digital Service content style guide and the
  ``plainlanguage.gov`` federal guidelines.
* French: the "langage clair" guidance of the Delegation generale a la langue
  francaise et aux langues de France, and the COMPRENDRE recommendations used
  by French public administrations.

Both are listed with their URLs in the README and in the report's references.

The checker reports findings; it never edits text. Deciding what to do with a
finding is the rewriter's job, and releasing the result is the human's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from typing import Iterable

from .readability import Language, count_syllables, split_sentences, split_words

__all__ = ["Finding", "check_rules", "LONG_SENTENCE_WORDS", "JARGON"]

# A sentence longer than this is flagged. Both standards cited above recommend
# an average around 15-20 words; 25 is the point at which they call a sentence
# too long, so it is used here as the threshold for a finding.
LONG_SENTENCE_WORDS = 25

# Administrative words and the plain alternatives the two standards suggest.
# The list is short on purpose: every entry has to be defensible, and a long
# machine-generated list would be impossible to justify at the oral check.
JARGON: dict[Language, dict[str, str]] = {
    "en": {
        "notwithstanding": "despite",
        "hereinafter": "from now on",
        "aforementioned": "this",
        "pursuant to": "under",
        "in accordance with": "under",
        "in the event that": "if",
        "in order to": "to",
        "prior to": "before",
        "subsequent to": "after",
        "commence": "start",
        "terminate": "end",
        "utilise": "use",
        "utilize": "use",
        "endeavour": "try",
        "ascertain": "find out",
        "furnish": "give",
        "forthwith": "now",
        "shall be entitled to": "can",
        "is required to": "must",
        "make an application": "apply",
        "at this point in time": "now",
        "in excess of": "more than",
        "with regard to": "about",
        "in respect of": "about",
    },
    "fr": {
        "nonobstant": "malgr\u00e9",
        "susmentionn\u00e9": "ce",
        "susvis\u00e9": "ce",
        "ci-apr\u00e8s d\u00e9nomm\u00e9": "appel\u00e9",
        "conform\u00e9ment aux dispositions de": "selon",
        "en application de": "selon",
        "dans l'hypoth\u00e8se o\u00f9": "si",
        "aux fins de": "pour",
        "pr\u00e9alablement \u00e0": "avant",
        "post\u00e9rieurement \u00e0": "apr\u00e8s",
        "il appartient au demandeur de": "vous devez",
        "il incombe au demandeur de": "vous devez",
        "il convient de": "vous devez",
        "est tenu de": "doit",
        "formuler une demande": "demander",
        "proc\u00e9der \u00e0 l'examen de": "examiner",
        "en cas de non-respect": "si vous ne respectez pas",
        "\u00e0 compter de": "\u00e0 partir de",
        "au titre de": "pour",
        "dans un d\u00e9lai n'exc\u00e9dant pas": "dans",
        "diligenter": "faire",
        "impartir": "donner",
    },
}

# Passive voice. English: a form of "be" followed by a past participle.
# French: a form of "etre" followed by a past participle. Both patterns
# over-match (an adjective can look like a participle), so the report states
# the measured false-positive rate rather than claiming the check is exact.
_PASSIVE_EN = re.compile(
    r"\b(?:is|are|was|were|be|been|being|will\s+be|has\s+been|have\s+been|"
    r"had\s+been|shall\s+be|may\s+be|must\s+be|can\s+be)\s+"
    r"(?:\w+ly\s+)?(\w+(?:ed|en|wn|ght))\b",
    re.IGNORECASE,
)
_PASSIVE_FR = re.compile(
    r"\b(?:est|sont|\u00e9tait|\u00e9taient|sera|seront|a\s+\u00e9t\u00e9|ont\s+\u00e9t\u00e9|"
    r"avait\s+\u00e9t\u00e9|peut\s+\u00eatre|doit\s+\u00eatre|doivent\s+\u00eatre|"
    r"\u00eatre)\s+(?:\w+ment\s+)?(\w+(?:\u00e9|\u00e9e|\u00e9s|\u00e9es|i|ie|is|ies|u|ue|us|ues))\b",
    re.IGNORECASE,
)

# Nominalisation: an action hidden inside a noun. "make an assessment of" is
# harder than "assess".
_NOMINAL_EN = re.compile(
    r"\b(?:make|makes|made|carry\s+out|carries\s+out|undertake|undertakes|"
    r"provide|provides|give|gives|effect|effects)\s+(?:an?|the)\s+(\w+(?:tion|sion|ment|ance|ence|al|sis))\b",
    re.IGNORECASE,
)
_NOMINAL_FR = re.compile(
    r"\b(?:proc\u00e9der\s+\u00e0|proc\u00e8de\s+\u00e0|effectuer|effectue|r\u00e9aliser|r\u00e9alise|"
    r"faire|fait|op\u00e9rer|proc\u00e9d\u00e9\s+\u00e0)\s+(?:une?|l[ae']|du|des)\s*"
    r"(\w+(?:tion|sion|ment|ance|ence|ure|age))\b",
    re.IGNORECASE,
)

# Who is being addressed? Plain-language guidance in both languages asks the
# writer to speak to the reader directly.
_IMPERSONAL_EN = re.compile(
    r"\b(?:it\s+is\s+(?:necessary|required|obligatory|incumbent)|"
    r"the\s+applicant\s+(?:is\s+required|must|shall)|"
    r"one\s+must)\b",
    re.IGNORECASE,
)
_IMPERSONAL_FR = re.compile(
    r"\b(?:il\s+est\s+(?:n\u00e9cessaire|obligatoire|requis|demand\u00e9)|"
    r"il\s+(?:convient|appartient|incombe)|"
    r"le\s+demandeur\s+(?:doit|devra)|nul\s+ne)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Finding:
    """One plain-language problem found in a text."""

    rule: str          # machine-readable rule name
    message: str       # what is wrong, in plain words
    excerpt: str       # the text that triggered the finding
    start: int         # character offsets in the text that was checked
    end: int
    suggestion: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _scan(pattern: re.Pattern, text: str, rule: str, message: str) -> Iterable[Finding]:
    for match in pattern.finditer(text):
        yield Finding(
            rule=rule,
            message=message,
            excerpt=match.group(0).strip(),
            start=match.start(),
            end=match.end(),
        )


def check_rules(text: str, lang: Language) -> list[Finding]:
    """Return every plain-language finding in ``text``, in document order.

    An empty list means the deterministic checks found nothing. It does not
    mean the text is in plain language: these checks catch surface features,
    not confused reasoning or a missing explanation.
    """
    if lang not in ("fr", "en"):
        raise ValueError(f"language must be 'fr' or 'en', got {lang!r}")

    findings: list[Finding] = []

    # 1. Sentences that are too long.
    cursor = 0
    for sentence in split_sentences(text, lang):
        position = text.find(sentence, cursor)
        if position < 0:
            position = cursor
        cursor = position + len(sentence)
        n_words = len(split_words(sentence))
        if n_words > LONG_SENTENCE_WORDS:
            findings.append(
                Finding(
                    rule="long_sentence",
                    message=(
                        f"This sentence has {n_words} words. Sentences longer than "
                        f"{LONG_SENTENCE_WORDS} words are hard to follow; split it."
                    ),
                    excerpt=sentence[:160],
                    start=position,
                    end=position + len(sentence),
                )
            )

    # 2. Administrative wording with a known plain alternative.
    lowered = text.lower()
    for term, plain in sorted(JARGON[lang].items(), key=lambda kv: -len(kv[0])):
        for match in re.finditer(r"\b" + re.escape(term) + r"\b", lowered):
            findings.append(
                Finding(
                    rule="jargon",
                    message=f"\u201c{term}\u201d is administrative wording.",
                    excerpt=text[match.start():match.end()],
                    start=match.start(),
                    end=match.end(),
                    suggestion=plain,
                )
            )

    # 3. Passive voice.
    findings.extend(
        _scan(
            _PASSIVE_EN if lang == "en" else _PASSIVE_FR,
            text,
            "passive_voice",
            "Passive voice hides who acts. Say who does what.",
        )
    )

    # 4. An action hidden inside a noun.
    findings.extend(
        _scan(
            _NOMINAL_EN if lang == "en" else _NOMINAL_FR,
            text,
            "nominalisation",
            "An action is hidden inside a noun. Use the verb instead.",
        )
    )

    # 5. The reader is not addressed.
    findings.extend(
        _scan(
            _IMPERSONAL_EN if lang == "en" else _IMPERSONAL_FR,
            text,
            "impersonal",
            "Address the reader directly, as \u201cyou\u201d.",
        )
    )

    # 6. Very long words, which drive both reading-ease formulas.
    for match in re.finditer(r"[^\W\d_]{14,}", text, re.UNICODE):
        word = match.group(0)
        if count_syllables(word, lang) >= 5:
            findings.append(
                Finding(
                    rule="long_word",
                    message=f"\u201c{word}\u201d is long. Use a shorter word if one exists.",
                    excerpt=word,
                    start=match.start(),
                    end=match.end(),
                )
            )

    findings.sort(key=lambda f: (f.start, f.rule))
    return findings
