"""Turning one evaluation run into the figures the report quotes.

The assignment asks for three things: readability before and after, the rate
of meaning changes the fact checker detects, and the agreement between the
checker and my own manual reading. The grading scheme asks for a fourth:
failures reported, not only successes. All four are computed here, from the
records the harness writes, so that every number in the report can be
reproduced by re-running the script on the stored results.

Two deliberate choices:

* A document whose fact-checker answer could not be parsed is **not** counted
  as faithful and **not** counted as changed. It is counted as a failure of
  the checker and excluded from the meaning-change rate, with the number of
  exclusions printed next to the rate. Folding it either way would move a
  headline figure for a reason that has nothing to do with the rewrite.

* Means are reported with the number of documents they average over. A mean
  over three documents and a mean over fifteen look identical on a slide and
  are not the same evidence.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Iterable

from .agreement import AgreementReport

__all__ = ["DocumentRecord", "summarise", "format_summary"]

LANGUAGES = ("fr", "en")


@dataclass
class DocumentRecord:
    """Everything one document contributed to the run."""

    document_id: str
    language: str
    words: int
    sections: int
    failed_sections: int
    reading_ease_before: float
    reading_ease_after: float
    lix_before: float
    lix_after: float
    grade_level_before: float | None
    grade_level_after: float | None
    verdict: str                      # "faithful", "changed" or "unparseable"
    changed_sections: int
    unparseable_sections: int
    high_severity_issues: int
    low_severity_issues: int
    issues_by_type: dict[str, int] = field(default_factory=dict)
    issues_by_source: dict[str, int] = field(default_factory=dict)
    blocked: bool = False
    error: str | None = None

    @property
    def reading_ease_delta(self) -> float:
        return self.reading_ease_after - self.reading_ease_before

    @property
    def lix_delta(self) -> float:
        return self.lix_after - self.lix_before

    @property
    def easier(self) -> bool:
        """Easier on both measures at once, which is the honest test."""
        return self.reading_ease_delta > 0 and self.lix_delta < 0

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "language": self.language,
            "words": self.words,
            "sections": self.sections,
            "failed_sections": self.failed_sections,
            "reading_ease_before": round(self.reading_ease_before, 2),
            "reading_ease_after": round(self.reading_ease_after, 2),
            "reading_ease_delta": round(self.reading_ease_delta, 2),
            "lix_before": round(self.lix_before, 2),
            "lix_after": round(self.lix_after, 2),
            "lix_delta": round(self.lix_delta, 2),
            "grade_level_before": self.grade_level_before,
            "grade_level_after": self.grade_level_after,
            "easier_on_both": self.easier,
            "verdict": self.verdict,
            "changed_sections": self.changed_sections,
            "unparseable_sections": self.unparseable_sections,
            "high_severity_issues": self.high_severity_issues,
            "low_severity_issues": self.low_severity_issues,
            "issues_by_type": self.issues_by_type,
            "issues_by_source": self.issues_by_source,
            "blocked_at_checkpoint": self.blocked,
            "error": self.error,
        }


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 2) if values else None


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 2) if values else None


def _stdev(values: list[float]) -> float | None:
    return round(statistics.stdev(values), 2) if len(values) > 1 else None


def _readability_block(records: list[DocumentRecord]) -> dict:
    """Before and after, for one group of documents."""
    ease_before = [r.reading_ease_before for r in records]
    ease_after = [r.reading_ease_after for r in records]
    lix_before = [r.lix_before for r in records]
    lix_after = [r.lix_after for r in records]
    ease_delta = [r.reading_ease_delta for r in records]
    lix_delta = [r.lix_delta for r in records]

    return {
        "documents": len(records),
        "reading_ease": {
            "before_mean": _mean(ease_before),
            "after_mean": _mean(ease_after),
            "delta_mean": _mean(ease_delta),
            "delta_median": _median(ease_delta),
            "delta_stdev": _stdev(ease_delta),
            "improved": sum(1 for d in ease_delta if d > 0),
        },
        "lix": {
            "before_mean": _mean(lix_before),
            "after_mean": _mean(lix_after),
            "delta_mean": _mean(lix_delta),
            "delta_median": _median(lix_delta),
            "delta_stdev": _stdev(lix_delta),
            "improved": sum(1 for d in lix_delta if d < 0),
        },
        "easier_on_both_measures": sum(1 for r in records if r.easier),
        "harder_on_at_least_one": sum(1 for r in records if not r.easier),
    }


def _meaning_block(records: list[DocumentRecord]) -> dict:
    """The rate of meaning changes the fact checker reported."""
    usable = [r for r in records if r.verdict in ("faithful", "changed")]
    changed = [r for r in usable if r.verdict == "changed"]
    excluded = [r for r in records if r.verdict == "unparseable"]

    sections = sum(r.sections for r in records)
    changed_sections = sum(r.changed_sections for r in records)

    by_type: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for record in records:
        for key, count in record.issues_by_type.items():
            by_type[key] = by_type.get(key, 0) + count
        for key, count in record.issues_by_source.items():
            by_source[key] = by_source.get(key, 0) + count

    return {
        "documents_with_a_usable_verdict": len(usable),
        "documents_excluded_as_unparseable": len(excluded),
        "documents_with_a_meaning_change": len(changed),
        "document_meaning_change_rate": (
            round(len(changed) / len(usable), 4) if usable else None
        ),
        "sections": sections,
        "sections_with_a_meaning_change": changed_sections,
        "section_meaning_change_rate": (
            round(changed_sections / sections, 4) if sections else None
        ),
        "high_severity_issues": sum(r.high_severity_issues for r in records),
        "low_severity_issues": sum(r.low_severity_issues for r in records),
        "issues_by_type": dict(sorted(by_type.items())),
        "issues_by_source": dict(sorted(by_source.items())),
        "documents_blocked_at_the_checkpoint": sum(1 for r in records if r.blocked),
    }


def _failure_block(records: list[DocumentRecord]) -> dict:
    """R5 asks for failures, not only successes."""
    return {
        "documents_run": len(records),
        "documents_with_a_rewriter_error": sum(1 for r in records if r.failed_sections),
        "failed_sections": sum(r.failed_sections for r in records),
        "unparseable_fact_check_answers": sum(r.unparseable_sections for r in records),
        "documents_that_did_not_run": [
            {"document_id": r.document_id, "error": r.error}
            for r in records if r.error
        ],
        "documents_not_easier_on_both_measures": [
            r.document_id for r in records if not r.easier
        ],
    }


def summarise(
    records: Iterable[DocumentRecord],
    *,
    agreement: AgreementReport | None = None,
    usage: dict | None = None,
) -> dict:
    """Every figure the report quotes about the evaluation."""
    records = list(records)
    by_language = {
        lang: [r for r in records if r.language == lang] for lang in LANGUAGES
    }

    summary: dict = {
        "corpus": {
            "documents": len(records),
            **{f"documents_{lang}": len(by_language[lang]) for lang in LANGUAGES},
            "words": sum(r.words for r in records),
            "sections": sum(r.sections for r in records),
        },
        "readability": {
            "all": _readability_block(records),
            **{lang: _readability_block(by_language[lang]) for lang in LANGUAGES},
        },
        "meaning": {
            "all": _meaning_block(records),
            **{lang: _meaning_block(by_language[lang]) for lang in LANGUAGES},
        },
        "failures": _failure_block(records),
        "documents": [r.as_dict() for r in records],
    }
    if agreement is not None:
        summary["agreement_with_manual_check"] = agreement.as_dict()
    if usage is not None:
        summary["usage"] = usage
    return summary


def _fmt(value: float | None, suffix: str = "") -> str:
    return "n/a" if value is None else f"{value:+.2f}{suffix}" if suffix == "" else f"{value}{suffix}"


def format_summary(summary: dict) -> str:
    """The same figures as plain text, for the terminal and the video."""
    lines: list[str] = []
    corpus = summary["corpus"]
    lines.append(
        f"Corpus: {corpus['documents']} documents "
        f"({corpus['documents_fr']} fr, {corpus['documents_en']} en), "
        f"{corpus['words']} words, {corpus['sections']} sections"
    )
    lines.append("")

    lines.append("Readability")
    lines.append(
        f"{'':<10}{'n':>4}{'ease before':>14}{'ease after':>13}"
        f"{'LIX before':>13}{'LIX after':>12}{'easier on both':>17}"
    )
    for key in ("all", "fr", "en"):
        block = summary["readability"][key]
        if not block["documents"]:
            continue
        ease, lix = block["reading_ease"], block["lix"]
        lines.append(
            f"{key:<10}{block['documents']:>4}"
            f"{ease['before_mean']:>14}{ease['after_mean']:>13}"
            f"{lix['before_mean']:>13}{lix['after_mean']:>12}"
            f"{block['easier_on_both_measures']:>13}/{block['documents']:<3}"
        )
    lines.append("")

    lines.append("Meaning changes reported by the fact checker")
    for key in ("all", "fr", "en"):
        block = summary["meaning"][key]
        if not block["documents_with_a_usable_verdict"] and not block["sections"]:
            continue
        rate = block["document_meaning_change_rate"]
        rate_text = "n/a" if rate is None else f"{rate:.1%}"
        lines.append(
            f"  {key:<4} {block['documents_with_a_meaning_change']}"
            f"/{block['documents_with_a_usable_verdict']} documents ({rate_text}), "
            f"{block['high_severity_issues']} high-severity issues, "
            f"{block['documents_blocked_at_the_checkpoint']} blocked at the checkpoint"
        )
    issues = summary["meaning"]["all"]["issues_by_type"]
    if issues:
        lines.append("  issues by type: " + ", ".join(f"{k} {v}" for k, v in issues.items()))
    sources = summary["meaning"]["all"]["issues_by_source"]
    if sources:
        lines.append("  detected by:    " + ", ".join(f"{k} {v}" for k, v in sources.items()))
    lines.append("")

    failures = summary["failures"]
    lines.append("Failures")
    lines.append(f"  rewriter errors (sections):     {failures['failed_sections']}")
    lines.append(f"  unparseable fact-check answers: {failures['unparseable_fact_check_answers']}")
    lines.append(
        f"  documents not easier on both:   "
        f"{len(failures['documents_not_easier_on_both_measures'])}"
    )
    if failures["documents_that_did_not_run"]:
        lines.append("  documents that did not run:")
        for item in failures["documents_that_did_not_run"]:
            lines.append(f"    {item['document_id']}: {item['error']}")

    if "agreement_with_manual_check" in summary:
        agreement = summary["agreement_with_manual_check"]
        lines.append("")
        lines.append("Agreement with my manual check")
        lines.append(f"  documents compared: {agreement['documents_compared']}")
        if not agreement["meets_minimum_of_10"]:
            lines.append("  (the assignment asks for at least 10)")
        lines.append(f"  observed agreement: {agreement['observed_agreement']:.1%}")
        kappa = agreement["cohens_kappa"]
        if kappa is None:
            lines.append(f"  Cohen's kappa:      undefined - {agreement['kappa_note']}")
        else:
            lines.append(
                f"  Cohen's kappa:      {kappa} ({agreement['kappa_interpretation']})"
            )

    if "usage" in summary and summary["usage"]:
        usage = summary["usage"]
        lines.append("")
        lines.append("API usage")
        lines.append(
            f"  calls: {usage.get('calls')} "
            f"({usage.get('cached_calls')} served from the cache), "
            f"tokens: {usage.get('total_tokens')}"
        )
        cost = usage.get("cost_usd")
        lines.append(
            f"  cost:  {'unknown - ' + str(usage.get('cost_note')) if cost is None else f'US${cost}'}"
        )

    return "\n".join(lines)
