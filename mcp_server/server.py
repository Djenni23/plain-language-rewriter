"""MCP server for the bilingual plain-language rewriting assistant.

This is the project's own MCP server, required by R2. It exposes four tools,
two resources and one prompt over stdio, so any standard MCP client can use it.

    Tools
        readability_scores     measure one text
        compare_readability    measure an original against its rewrite
        split_document         cut a document into rewritable sections
        check_plain_language   list plain-language rule violations

    Resources
        plain-language://rules/en
        plain-language://rules/fr

    Prompt
        rewrite_section        the instruction given to the rewriter subagent

Design note, for the report. Everything this server returns is computed by
deterministic Python: no tool here calls a language model. That separation is
the point of the architecture. The model rewrites text; the server measures it.
If the model also produced the measurements, a claim such as "readability
improved by 20 points" would be the model marking its own homework, and the
evaluation would prove nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .readability import readability
from .rules import check_rules
from .segmentation import split_into_sections

RESOURCES = Path(__file__).parent / "resources"

server = MCPServer(
    name="plain-language",
    title="Plain-language toolkit (French and English)",
    version="0.1.0",
    instructions=(
        "Tools for rewriting French and English public-service documents in "
        "plain language. Measure a text with readability_scores, cut a long "
        "document into sections with split_document, and list the rule "
        "violations in a passage with check_plain_language. Read the rules "
        "for a language from plain-language://rules/{en,fr} before rewriting. "
        "Every figure these tools return is computed in Python, not by a "
        "language model, so it can be quoted as evidence."
    ),
)


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------

@server.tool(
    description=(
        "Measure the readability of a text. Returns sentence and word counts, "
        "Flesch Reading Ease (English) or Kandel-Moles Reading Ease (French), "
        "Flesch-Kincaid grade level and Gunning Fog (English only), and LIX, "
        "which is comparable between the two languages. Higher reading ease "
        "and lower LIX mean an easier text."
    )
)
def readability_scores(text: str, language: str) -> dict[str, Any]:
    """Compute every readability figure for ``text``.

    Args:
        text: the passage to measure.
        language: "fr" or "en".
    """
    return readability(text, language).as_dict()  # type: ignore[arg-type]


@server.tool(
    description=(
        "Measure an original passage and its rewritten version together, and "
        "return the change in every readability figure. Use this to check "
        "whether a rewrite actually made the text easier, rather than only "
        "shorter."
    )
)
def compare_readability(original: str, rewritten: str, language: str) -> dict[str, Any]:
    """Compare the readability of ``original`` and ``rewritten``.

    Args:
        original: the source passage.
        rewritten: the plain-language version.
        language: "fr" or "en".
    """
    before = readability(original, language)  # type: ignore[arg-type]
    after = readability(rewritten, language)  # type: ignore[arg-type]

    delta: dict[str, float | None] = {}
    for field in ("reading_ease", "grade_level", "gunning_fog", "lix",
                  "words_per_sentence", "syllables_per_word"):
        a, b = getattr(before, field), getattr(after, field)
        delta[field] = None if a is None or b is None else round(b - a, 2)

    return {
        "before": before.as_dict(),
        "after": after.as_dict(),
        "delta": delta,
        "easier": (
            after.reading_ease > before.reading_ease and after.lix < before.lix
        ),
        "length_ratio": round(after.words / before.words, 3) if before.words else None,
    }


@server.tool(
    description=(
        "Split a document into sections that can be rewritten one at a time. "
        "Splits on headings, then on paragraph boundaries when a section is "
        "longer than max_words. Each section carries a stable identifier and "
        "its character offsets in the source, so a rewritten section can "
        "always be matched back to the passage it came from."
    )
)
def split_document(text: str, max_words: int = 350) -> dict[str, Any]:
    """Cut ``text`` into sections of at most ``max_words`` words.

    Args:
        text: the whole document.
        max_words: word budget per section. A single paragraph longer than the
            budget is kept whole rather than cut in the middle of a sentence.
    """
    sections = split_into_sections(text, max_words)
    return {
        "count": len(sections),
        "total_words": sum(s.words for s in sections),
        "sections": [s.as_dict() for s in sections],
    }


@server.tool(
    description=(
        "List the plain-language problems in a passage: sentences over 25 "
        "words, administrative jargon with a suggested plain alternative, "
        "passive voice, actions hidden inside nouns, impersonal constructions "
        "that do not address the reader, and very long words. Returns the "
        "findings with their character offsets. An empty list means the "
        "surface checks found nothing; it does not certify the text is clear."
    )
)
def check_plain_language(text: str, language: str) -> dict[str, Any]:
    """Run every deterministic plain-language check over ``text``.

    Args:
        text: the passage to check.
        language: "fr" or "en".
    """
    findings = check_rules(text, language)  # type: ignore[arg-type]
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.rule] = counts.get(finding.rule, 0) + 1
    return {
        "count": len(findings),
        "by_rule": counts,
        "findings": [f.as_dict() for f in findings],
    }


# --------------------------------------------------------------------------
# Resources
# --------------------------------------------------------------------------

def _read_rules(filename: str) -> str:
    path = RESOURCES / filename
    if not path.is_file():
        raise FileNotFoundError(f"missing resource file: {path}")
    return path.read_text(encoding="utf-8")


@server.resource(
    "plain-language://rules/en",
    name="Plain-language rules (English)",
    description=(
        "The plain-language rules the rewriter must follow for English, based "
        "on the UK Government Digital Service style guide and plainlanguage.gov."
    ),
    mime_type="text/markdown",
)
def rules_en() -> str:
    return _read_rules("plain_language_en.md")


@server.resource(
    "plain-language://rules/fr",
    name="R\u00e8gles de langage clair (fran\u00e7ais)",
    description=(
        "The plain-language rules the rewriter must follow for French, based "
        "on the guidance of the Delegation generale a la langue francaise."
    ),
    mime_type="text/markdown",
)
def rules_fr() -> str:
    return _read_rules("plain_language_fr.md")


# --------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------

@server.prompt(
    name="rewrite_section",
    description=(
        "The instruction given to the rewriter subagent for one section. It "
        "states the one rule that outranks every readability target: nothing "
        "may be added, dropped or changed in meaning."
    ),
)
def rewrite_section(section_text: str, language: str = "en") -> str:
    """Build the rewriting instruction for one section.

    Args:
        section_text: the passage to rewrite.
        language: "fr" or "en".
    """
    label = "French" if language == "fr" else "English"
    return (
        f"Rewrite the {label} passage below in plain language.\n\n"
        "Rules, in order of priority:\n"
        "1. Do not change the meaning. Do not add a fact, a figure, a date, a "
        "condition or an obligation that is not in the original. Do not drop "
        "one either. This rule outranks every other rule here.\n"
        "2. Keep every number, date, amount, deadline, article reference and "
        "proper name exactly as written.\n"
        "3. Write in the same language as the original. Do not translate.\n"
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


def main() -> None:
    """Entry point: serve over stdio, the transport MCP clients expect."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
