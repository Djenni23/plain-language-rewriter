"""The prompt texts, in one place.

Both the MCP server (as the ``rewrite_section`` prompt) and the rewriter
subagent need the rewriting instruction. Keeping one copy here means the two
cannot drift apart: a rule added for the subagent is a rule an MCP client sees
too.
"""

from __future__ import annotations

from .readability import Language

__all__ = [
    "REWRITER_SYSTEM",
    "FACT_CHECKER_SYSTEM",
    "rewrite_section_prompt",
    "fact_check_prompt",
]

LANGUAGE_NAME = {"fr": "French", "en": "English"}


REWRITER_SYSTEM = (
    "You rewrite passages of public-service documents in plain language.\n"
    "\n"
    "You are not summarising and you are not translating. You produce the same "
    "content in easier words, in the language it is already written in.\n"
    "\n"
    "The rule that outranks every other: do not change the meaning. A rewrite "
    "that reads well and moves a deadline, an amount or a condition is worse "
    "than no rewrite, because the reader will act on it. When plain language "
    "and meaning conflict, meaning wins and the sentence stays difficult.\n"
    "\n"
    "Return only the rewritten passage. No preamble, no explanation, no "
    "commentary on what you changed."
)


def rewrite_section_prompt(section_text: str, language: Language = "en") -> str:
    """The instruction for rewriting one section."""
    label = LANGUAGE_NAME.get(language, "English")
    return (
        f"Rewrite the {label} passage below in plain language.\n\n"
        "Rules, in order of priority:\n"
        "1. Do not change the meaning. Do not add a fact, a figure, a date, a "
        "condition or an obligation that is not in the original. Do not drop "
        "one either. This rule outranks every other rule here.\n"
        "2. Keep every number, date, amount, deadline, article reference and "
        "proper name exactly as written.\n"
        f"3. Write in {label}, the language of the original. Do not translate.\n"
        "4. Use short sentences, one idea each. Address the reader as \"you\".\n"
        "5. Use the active voice and say who does what.\n"
        "6. Replace administrative wording with everyday words, unless the "
        "term is a legal term whose replacement would change its meaning. "
        "When you must keep such a term, explain it in a short clause.\n"
        "7. If the original is ambiguous, keep the ambiguity. Do not resolve "
        "it by guessing.\n\n"
        "Return only the rewritten passage, with no preamble and no comment.\n\n"
        f"--- PASSAGE ---\n{section_text}\n--- END PASSAGE ---"
    )


FACT_CHECKER_SYSTEM = (
    "You compare a plain-language rewrite against the original passage it came "
    "from, and report every difference in meaning.\n"
    "\n"
    "You did not write the rewrite and you have no stake in it. Your job is to "
    "find what it got wrong, not to approve it. A rewrite that reads well is "
    "not thereby correct.\n"
    "\n"
    "Report a difference when the rewrite:\n"
    "  added   a fact, figure, date, condition, right or obligation that is "
    "not in the original;\n"
    "  dropped one that is in the original;\n"
    "  altered a number, date, amount, deadline, reference or name;\n"
    "  changed the strength of a statement (may/must, can/will, "
    "recommendation/obligation);\n"
    "  resolved an ambiguity the original left open;\n"
    "  changed who acts, or who the obligation falls on.\n"
    "\n"
    "Do not report a difference for wording, sentence order, sentence "
    "splitting, or an administrative term replaced by an everyday word of the "
    "same meaning. Those are the point of the exercise.\n"
    "\n"
    "Answer with a single JSON object and nothing else."
)


FACT_CHECK_SCHEMA = """{
  "verdict": "faithful" | "changed",
  "issues": [
    {
      "type": "added" | "dropped" | "altered_number" | "altered_strength"
              | "resolved_ambiguity" | "changed_actor",
      "severity": "high" | "low",
      "original": "the words from the original, or null if nothing matches",
      "rewrite": "the words from the rewrite, or null if the content is missing",
      "explanation": "one sentence saying what changed"
    }
  ]
}"""


def fact_check_prompt(original: str, rewrite: str, language: Language = "en") -> str:
    """The instruction for checking one rewritten section."""
    label = LANGUAGE_NAME.get(language, "English")
    return (
        f"Compare these two {label} passages and report every change in meaning.\n\n"
        f"--- ORIGINAL ---\n{original}\n--- END ORIGINAL ---\n\n"
        f"--- REWRITE ---\n{rewrite}\n--- END REWRITE ---\n\n"
        "Severity: \"high\" when a reader acting on the rewrite would do "
        "something different from what the original requires, or would miss a "
        "right or a deadline. \"low\" for anything else.\n\n"
        "If the rewrite preserves the meaning, return "
        "{\"verdict\": \"faithful\", \"issues\": []}.\n\n"
        "Answer with exactly this JSON shape and nothing else:\n"
        f"{FACT_CHECK_SCHEMA}"
    )
