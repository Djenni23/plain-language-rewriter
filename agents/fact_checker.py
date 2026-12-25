"""The fact-checker subagent.

The second role required by R4, and the part of the system the whole project
rests on. It compares a rewrite with its original and reports every change in
meaning.

It runs as a separate call with its own system prompt and no sight of the
rewriter's reasoning. It is told what it is judging, not who wrote it.

Two checks are deliberately **not** left to the model:

* numbers, dates and amounts are extracted with a regular expression and
  compared as sets, in Python, before the model is asked anything;
* the model's answer must parse as JSON matching the expected shape, or the
  result is marked unparseable rather than quietly treated as "faithful".

A fact checker that fails open would make every evaluation figure meaningless.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict

from mcp_server.prompts import FACT_CHECKER_SYSTEM, fact_check_prompt
from mcp_server.readability import Language

from .client import Completion, LLMClient

__all__ = ["Issue", "FactCheckResult", "FactChecker", "extract_figures"]

ISSUE_TYPES = {
    "added", "dropped", "altered_number", "altered_strength",
    "resolved_ambiguity", "changed_actor",
}

# Numbers, amounts, percentages and dates, in both languages. Thousands may be
# separated by a space (French), a non-breaking space, a comma or a full stop.
_FIGURE = re.compile(
    r"""(?<![\w/])(
        \d{1,3}(?:[ \u00a0.,]\d{3})+(?:[.,]\d+)?   # 1 250,50  or  1,250.50
      | \d+(?:[.,]\d+)?\s*%                        # 15 %
      | \d{1,2}[/-]\d{1,2}[/-]\d{2,4}              # 03/04/2026
      | \d+(?:[.,]\d+)?                            # 28
    )(?![\w])""",
    re.VERBOSE,
)


def _normalise_figure(raw: str) -> str:
    """Make "1 250,50", "1250.50" and "1,250.50" compare equal."""
    text = raw.strip().replace("\u00a0", " ")
    if text.endswith("%"):
        return _normalise_figure(text[:-1].strip()) + "%"
    if re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", text):
        return text.replace("-", "/")
    # Strip thousands separators, then settle on "." for the decimal mark.
    text = re.sub(r"(?<=\d)[ ](?=\d{3}\b)", "", text)
    if "," in text and "." in text:
        text = text.replace("," if text.rfind(",") < text.rfind(".") else ".", "")
    text = text.replace(",", ".")
    if re.fullmatch(r"\d+\.\d+", text):
        text = text.rstrip("0").rstrip(".")
    return text


def extract_figures(text: str) -> set[str]:
    """Every number, amount, percentage and numeric date in ``text``."""
    return {_normalise_figure(m.group(1)) for m in _FIGURE.finditer(text)}


@dataclass(frozen=True)
class Issue:
    """One reported change in meaning."""

    type: str
    severity: str
    explanation: str
    original: str | None = None
    rewrite: str | None = None
    source: str = "model"   # "model" or "python" for the deterministic check

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class FactCheckResult:
    """What the fact checker concluded about one section."""

    section_id: str
    verdict: str                      # "faithful", "changed" or "unparseable"
    issues: list[Issue] = field(default_factory=list)
    completion: Completion | None = None
    raw: str = ""

    @property
    def high_severity(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "high"]

    @property
    def blocks_release(self) -> bool:
        """A high-severity issue, or an answer that could not be read."""
        return self.verdict == "unparseable" or bool(self.high_severity)

    def as_dict(self) -> dict:
        return {
            "section_id": self.section_id,
            "verdict": self.verdict,
            "issues": [i.as_dict() for i in self.issues],
            "high_severity_count": len(self.high_severity),
            "blocks_release": self.blocks_release,
            "model": self.completion.model if self.completion else None,
            "from_cache": self.completion.from_cache if self.completion else None,
        }


def _parse_json(text: str) -> dict | None:
    """Pull the JSON object out of a model answer, or return ``None``."""
    text = text.strip()
    fence = re.match(r"^```(?:json)?\s*\n(.*?)\n```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


class FactChecker:
    """Compares a rewrite with its original and reports meaning changes."""

    def __init__(self, client: LLMClient, max_tokens: int = 1500) -> None:
        self.client = client
        self.max_tokens = max_tokens

    def check(
        self,
        section_id: str,
        original: str,
        rewrite: str,
        language: Language,
    ) -> FactCheckResult:
        """Check one rewritten section."""
        issues: list[Issue] = []

        # Deterministic pass first. A figure that vanished or appeared is a
        # fact, not a judgement, so it does not need a model and must not
        # depend on one.
        before, after = extract_figures(original), extract_figures(rewrite)
        for missing in sorted(before - after):
            issues.append(Issue(
                type="dropped",
                severity="high",
                explanation=f"the figure {missing} is in the original but not in the rewrite",
                original=missing,
                rewrite=None,
                source="python",
            ))
        for invented in sorted(after - before):
            issues.append(Issue(
                type="added",
                severity="high",
                explanation=f"the figure {invented} is in the rewrite but not in the original",
                original=None,
                rewrite=invented,
                source="python",
            ))

        completion = self.client.complete(
            system=FACT_CHECKER_SYSTEM,
            user=fact_check_prompt(original, rewrite, language),
            max_tokens=self.max_tokens,
            temperature=0.0,
        )

        data = _parse_json(completion.text)
        if data is None or "verdict" not in data:
            # Fail closed: an unreadable answer is never "faithful".
            return FactCheckResult(
                section_id=section_id,
                verdict="unparseable",
                issues=issues,
                completion=completion,
                raw=completion.text,
            )

        for raw_issue in data.get("issues") or []:
            if not isinstance(raw_issue, dict):
                continue
            issue_type = str(raw_issue.get("type", "")).strip()
            severity = str(raw_issue.get("severity", "")).strip().lower()
            issues.append(Issue(
                type=issue_type if issue_type in ISSUE_TYPES else "added",
                severity=severity if severity in ("high", "low") else "high",
                explanation=str(raw_issue.get("explanation", "")).strip(),
                original=raw_issue.get("original"),
                rewrite=raw_issue.get("rewrite"),
                source="model",
            ))

        verdict = "changed" if issues else "faithful"
        return FactCheckResult(
            section_id=section_id,
            verdict=verdict,
            issues=issues,
            completion=completion,
            raw=completion.text,
        )
