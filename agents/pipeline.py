"""The pipeline, and the human checkpoint required by R6.

What the agents may do on their own:

* read a document and split it into sections;
* measure readability, before and after;
* rewrite a section;
* check a rewrite against its original and report meaning changes;
* assemble a proposed document and write it to the review queue.

What they may **not** do without explicit human approval:

* release a rewritten document, that is, write it to the released directory.

``release`` refuses unless it is handed an ``Approval`` carrying a human
decision. There is no flag, no environment variable and no "auto-approve"
argument that bypasses it: the only way to release is for a person to call
``approve`` and name themselves. The check lives in this module rather than in
a prompt, because a rule a model is merely asked to follow is not a control.

The reviewer is shown, for every section: the original, the rewrite, the
readability change, and every fact-checker issue with its severity. A document
whose fact checker reported a high-severity issue, or whose answer could not
be parsed, is marked ``blocked`` and the reviewer has to override it
explicitly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from mcp_server.readability import Language, readability
from mcp_server.segmentation import split_into_sections

from .client import LLMClient, UsageTracker
from .fact_checker import FactCheckResult, FactChecker
from .rewriter import Rewriter, RewriteResult

__all__ = ["SectionOutcome", "ProposedDocument", "Approval", "Pipeline", "ReleaseRefused"]


class ReleaseRefused(RuntimeError):
    """Raised when something tries to release a document without approval."""


@dataclass
class SectionOutcome:
    """Everything known about one section after the two agents have run."""

    section_id: str
    title: str | None
    original: str
    rewrite: str | None
    rewrite_result: RewriteResult | None
    fact_check: FactCheckResult | None
    error: str | None = None

    @property
    def failed(self) -> bool:
        return self.error is not None

    @property
    def blocks_release(self) -> bool:
        if self.failed:
            return True
        return bool(self.fact_check and self.fact_check.blocks_release)

    def as_dict(self) -> dict:
        return {
            "section_id": self.section_id,
            "title": self.title,
            "original": self.original,
            "rewrite": self.rewrite,
            "error": self.error,
            "readability": (
                self.rewrite_result.as_dict() if self.rewrite_result else None
            ),
            "fact_check": self.fact_check.as_dict() if self.fact_check else None,
            "blocks_release": self.blocks_release,
        }


@dataclass
class ProposedDocument:
    """A rewritten document waiting for a human decision. Not released."""

    document_id: str
    language: Language
    original: str
    outcomes: list[SectionOutcome]
    usage: dict
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    @property
    def rewritten_text(self) -> str:
        parts: list[str] = []
        for outcome in self.outcomes:
            if outcome.title:
                parts.append(outcome.title)
            parts.append(outcome.rewrite if outcome.rewrite else outcome.original)
        return "\n\n".join(p for p in parts if p.strip())

    @property
    def blocked(self) -> bool:
        """True when at least one section must not be released as it stands."""
        return any(o.blocks_release for o in self.outcomes)

    def readability_change(self) -> dict:
        before = readability(self.original, self.language)
        after = readability(self.rewritten_text, self.language)
        return {
            "before": before.as_dict(),
            "after": after.as_dict(),
            "reading_ease_delta": round(after.reading_ease - before.reading_ease, 2),
            "lix_delta": round(after.lix - before.lix, 2),
        }

    def review_summary(self) -> str:
        """What the human reviewer reads before deciding."""
        change = self.readability_change()
        lines = [
            f"Document: {self.document_id}   language: {self.language}",
            f"Sections: {len(self.outcomes)}",
            f"Reading ease: {change['before']['reading_ease']} "
            f"-> {change['after']['reading_ease']} "
            f"({change['reading_ease_delta']:+})",
            f"LIX:          {change['before']['lix']} -> {change['after']['lix']} "
            f"({change['lix_delta']:+})",
            "",
        ]
        for outcome in self.outcomes:
            flag = "BLOCKED" if outcome.blocks_release else "ok"
            lines.append(f"[{flag}] {outcome.section_id}  {outcome.title or ''}".rstrip())
            if outcome.error:
                lines.append(f"    error: {outcome.error}")
            if outcome.fact_check:
                for issue in outcome.fact_check.issues:
                    lines.append(
                        f"    {issue.severity:<4} {issue.type:<18} "
                        f"({issue.source}) {issue.explanation}"
                    )
        if self.blocked:
            lines += ["", "This document cannot be released without an explicit override."]
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "language": self.language,
            "created_at": self.created_at,
            "blocked": self.blocked,
            "readability_change": self.readability_change(),
            "usage": self.usage,
            "sections": [o.as_dict() for o in self.outcomes],
        }


@dataclass(frozen=True)
class Approval:
    """A human decision. The only thing that unlocks a release."""

    document_id: str
    approved_by: str
    decision: str          # "approve" or "reject"
    override_block: bool = False
    note: str = ""
    decided_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "approved_by": self.approved_by,
            "decision": self.decision,
            "override_block": self.override_block,
            "note": self.note,
            "decided_at": self.decided_at,
        }


def approve(
    document: ProposedDocument,
    approved_by: str,
    *,
    override_block: bool = False,
    note: str = "",
) -> Approval:
    """Record a human approval. ``approved_by`` must name a person."""
    if not approved_by.strip():
        raise ValueError("approved_by must name the person who approved the release")
    return Approval(
        document_id=document.document_id,
        approved_by=approved_by.strip(),
        decision="approve",
        override_block=override_block,
        note=note,
    )


def reject(document: ProposedDocument, approved_by: str, note: str = "") -> Approval:
    """Record a human rejection."""
    if not approved_by.strip():
        raise ValueError("approved_by must name the person who rejected the release")
    return Approval(
        document_id=document.document_id,
        approved_by=approved_by.strip(),
        decision="reject",
        note=note,
    )


class Pipeline:
    """Runs both subagents over a document and stops at the human checkpoint."""

    def __init__(
        self,
        client: LLMClient,
        *,
        max_words: int = 350,
        output_dir: Path | None = None,
    ) -> None:
        self.rewriter = Rewriter(client)
        self.fact_checker = FactChecker(client)
        self.max_words = max_words
        self.output_dir = Path(output_dir) if output_dir else None

    def propose(self, document_id: str, text: str, language: Language) -> ProposedDocument:
        """Rewrite and check a document. Releases nothing."""
        usage = UsageTracker()
        outcomes: list[SectionOutcome] = []

        for section in split_into_sections(text, self.max_words):
            try:
                result = self.rewriter.rewrite(section, language)
            except ValueError as exc:
                outcomes.append(SectionOutcome(
                    section_id=section.id,
                    title=section.title,
                    original=section.text,
                    rewrite=None,
                    rewrite_result=None,
                    fact_check=None,
                    error=str(exc),
                ))
                continue

            usage.record(result.completion)
            check = self.fact_checker.check(
                section.id, section.text, result.rewrite, language
            )
            if check.completion:
                usage.record(check.completion)

            outcomes.append(SectionOutcome(
                section_id=section.id,
                title=section.title,
                original=section.text,
                rewrite=result.rewrite,
                rewrite_result=result,
                fact_check=check,
            ))

        document = ProposedDocument(
            document_id=document_id,
            language=language,
            original=text,
            outcomes=outcomes,
            usage=usage.summary(),
        )

        if self.output_dir:
            queue = self.output_dir / "pending"
            queue.mkdir(parents=True, exist_ok=True)
            (queue / f"{document_id}.json").write_text(
                json.dumps(document.as_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return document

    # ------------------------------------------------------------------
    # The checkpoint
    # ------------------------------------------------------------------

    def release(self, document: ProposedDocument, approval: Approval) -> Path:
        """Write the rewritten document out. Requires a human approval.

        Refuses when there is no approval, when the approval is for another
        document, when the decision is not "approve", and when the document is
        blocked and the approval does not carry an explicit override.
        """
        if not isinstance(approval, Approval):
            raise ReleaseRefused("a release requires an Approval from a human reviewer")
        if approval.document_id != document.document_id:
            raise ReleaseRefused(
                f"approval is for {approval.document_id!r}, "
                f"not {document.document_id!r}"
            )
        if approval.decision != "approve":
            raise ReleaseRefused(f"the reviewer did not approve: {approval.decision!r}")
        if document.blocked and not approval.override_block:
            raise ReleaseRefused(
                "the fact checker reported a high-severity issue or an "
                "unreadable answer; releasing needs override_block=True"
            )
        if self.output_dir is None:
            raise ReleaseRefused("no output directory was configured")

        released = self.output_dir / "released"
        released.mkdir(parents=True, exist_ok=True)

        path = released / f"{document.document_id}.txt"
        path.write_text(document.rewritten_text, encoding="utf-8")
        (released / f"{document.document_id}.approval.json").write_text(
            json.dumps(
                {"approval": approval.as_dict(), "document": document.as_dict()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return path
