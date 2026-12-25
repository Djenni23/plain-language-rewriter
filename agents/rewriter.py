"""The rewriter subagent.

One of the two roles required by R4. It rewrites a single section and nothing
else: it does not judge its own output, it does not decide whether a rewrite is
good enough, and it never releases anything. Those are the fact checker's job
and the human's job.

Why a separate agent and not one call that both rewrites and checks: a model
asked to criticise text it has just produced tends to approve it. Keeping the
roles in separate calls, with separate system prompts and no shared context,
is what makes the fact checker's verdict worth reporting. The evaluation
measures whether that holds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mcp_server.prompts import REWRITER_SYSTEM, rewrite_section_prompt
from mcp_server.readability import Language, readability
from mcp_server.segmentation import Section

from .client import Completion, LLMClient

__all__ = ["RewriteResult", "Rewriter"]

# Models sometimes wrap an answer in a fence or announce it first, despite the
# instruction. Stripping that is presentation, not content, so it is done here
# rather than counted as a failure.
_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n\s*```\s*$", re.DOTALL)
_PREAMBLE = re.compile(
    r"^\s*(?:here(?:'s| is)[^\n:]*:|voici[^\n:]*:|rewritten passage:?|"
    r"passage r\u00e9\u00e9crit\s*:?)\s*\n+",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RewriteResult:
    """A rewritten section, with the evidence needed to judge it."""

    section_id: str
    language: Language
    original: str
    rewrite: str
    completion: Completion
    reading_ease_before: float
    reading_ease_after: float
    lix_before: float
    lix_after: float

    @property
    def easier(self) -> bool:
        return (
            self.reading_ease_after > self.reading_ease_before
            and self.lix_after < self.lix_before
        )

    def as_dict(self) -> dict:
        return {
            "section_id": self.section_id,
            "language": self.language,
            "original": self.original,
            "rewrite": self.rewrite,
            "model": self.completion.model,
            "from_cache": self.completion.from_cache,
            "input_tokens": self.completion.input_tokens,
            "output_tokens": self.completion.output_tokens,
            "reading_ease_before": self.reading_ease_before,
            "reading_ease_after": self.reading_ease_after,
            "lix_before": self.lix_before,
            "lix_after": self.lix_after,
            "easier": self.easier,
        }


def _clean(text: str) -> str:
    """Remove a code fence or an announcing line the model added."""
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    text = _PREAMBLE.sub("", text)
    return text.strip()


class Rewriter:
    """Rewrites one section at a time in plain language."""

    def __init__(self, client: LLMClient, max_tokens: int = 2048) -> None:
        self.client = client
        self.max_tokens = max_tokens

    def rewrite(self, section: Section, language: Language) -> RewriteResult:
        """Rewrite ``section`` and measure the result.

        Raises ``ValueError`` when the model returns nothing usable. An empty
        rewrite is not silently turned into an empty section: dropping a
        passage is the worst failure this system can have, so it is raised
        rather than hidden.
        """
        completion = self.client.complete(
            system=REWRITER_SYSTEM,
            user=rewrite_section_prompt(section.text, language),
            max_tokens=self.max_tokens,
            temperature=0.0,
        )
        rewrite = _clean(completion.text)
        if not rewrite:
            raise ValueError(
                f"the rewriter returned nothing for section {section.id}; "
                "the original passage is kept and the section is marked failed"
            )

        before = readability(section.text, language)
        after = readability(rewrite, language)

        return RewriteResult(
            section_id=section.id,
            language=language,
            original=section.text,
            rewrite=rewrite,
            completion=completion,
            reading_ease_before=before.reading_ease,
            reading_ease_after=after.reading_ease,
            lix_before=before.lix,
            lix_after=after.lix,
        )
