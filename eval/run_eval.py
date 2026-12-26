"""Run the whole evaluation and write the results (requirement R5).

    python -m eval.run_eval                    # the full corpus, cached
    python -m eval.run_eval --limit 2          # a quick check, two documents
    python -m eval.run_eval --language fr      # one language
    python -m eval.run_eval --annotation-template

The command needs ANTHROPIC_API_KEY, because the evaluation measures the real
system. Responses are cached on disk by ``CachingClient``: running it a second
time after a change to the report costs nothing, which is how the project
stays inside the US$10 the directives allow.

Everything it writes goes to ``eval/results/``:

``results.json``        every figure the report quotes, and one record per document
``summary.txt``         the same figures as text, for the terminal and the video
``documents/<id>.json`` the full proposal for one document, sections and issues
``review/<id>.md``      original and rewrite side by side, for the manual check

The manual check itself is not automated and must not be: the agreement figure
is only worth something if a person read the documents. ``--annotation-template``
writes the empty sheet to fill in.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agents.client import AnthropicClient, CachingClient, LLMClient, load_pricing
from agents.pipeline import Pipeline, ProposedDocument

from .agreement import compare, load_annotations, write_annotation_template
from .corpus import CorpusError, Document, load_corpus
from .metrics import DocumentRecord, format_summary, summarise

__all__ = ["record_for", "run_evaluation", "main"]

EVAL_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVAL_DIR / "results"
ANNOTATIONS_FILE = EVAL_DIR / "annotations" / "manual_review.csv"


# --------------------------------------------------------------------------
# One document
# --------------------------------------------------------------------------

def record_for(document: Document, proposal: ProposedDocument) -> DocumentRecord:
    """Reduce one proposal to the numbers the evaluation reports.

    The document-level verdict fails closed. A document is called faithful
    only when every section was checked and every check came back clean.
    """
    checks = [o.fact_check for o in proposal.outcomes if o.fact_check is not None]
    unparseable = [c for c in checks if c.verdict == "unparseable"]
    changed = [c for c in checks if c.verdict == "changed"]

    if not checks or unparseable:
        verdict = "unparseable"
    elif changed:
        verdict = "changed"
    else:
        verdict = "faithful"

    by_type: dict[str, int] = {}
    by_source: dict[str, int] = {}
    high = low = 0
    for check in checks:
        for issue in check.issues:
            by_type[issue.type] = by_type.get(issue.type, 0) + 1
            by_source[issue.source] = by_source.get(issue.source, 0) + 1
            if issue.severity == "high":
                high += 1
            else:
                low += 1

    change = proposal.readability_change()
    before, after = change["before"], change["after"]

    return DocumentRecord(
        document_id=document.id,
        language=document.language,
        words=document.words,
        sections=len(proposal.outcomes),
        failed_sections=sum(1 for o in proposal.outcomes if o.failed),
        reading_ease_before=before["reading_ease"],
        reading_ease_after=after["reading_ease"],
        lix_before=before["lix"],
        lix_after=after["lix"],
        grade_level_before=before.get("grade_level"),
        grade_level_after=after.get("grade_level"),
        verdict=verdict,
        changed_sections=len(changed),
        unparseable_sections=len(unparseable),
        high_severity_issues=high,
        low_severity_issues=low,
        issues_by_type=by_type,
        issues_by_source=by_source,
        blocked=proposal.blocked,
    )


def review_sheet(document: Document, proposal: ProposedDocument) -> str:
    """Original and rewrite side by side, so the manual check is possible.

    The fact checker's verdict is printed at the bottom, not at the top, so
    that reading the two texts comes before seeing what the machine thought.
    Reading the verdict first would make the agreement figure worthless.
    """
    lines = [
        f"# {document.id} - {document.title}",
        "",
        f"Source: {document.citation()}",
        "",
        "Read the two columns, decide whether the rewrite changes what the",
        "document means, and write `faithful` or `changed` for this document in",
        "`eval/annotations/manual_review.csv`. The checker's own verdict is at",
        "the end of this file; do not read it first.",
        "",
    ]
    for outcome in proposal.outcomes:
        lines.append(f"## {outcome.section_id}  {outcome.title or ''}".rstrip())
        lines.append("")
        lines.append("### Original")
        lines.append("")
        lines.append(outcome.original)
        lines.append("")
        lines.append("### Rewrite")
        lines.append("")
        lines.append(outcome.rewrite if outcome.rewrite else f"_(no rewrite: {outcome.error})_")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("## What the fact checker reported")
    lines.append("")
    lines.append("```")
    lines.append(proposal.review_summary())
    lines.append("```")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------

def _merge_usage(usages: list[dict]) -> dict:
    """Add up the per-document usage, and price it only if every price is known."""
    per_model: dict[str, dict[str, int]] = {}
    calls = cached = input_tokens = output_tokens = 0

    for usage in usages:
        calls += usage.get("calls", 0)
        cached += usage.get("cached_calls", 0)
        input_tokens += usage.get("input_tokens", 0)
        output_tokens += usage.get("output_tokens", 0)
        for model, counts in (usage.get("per_model") or {}).items():
            bucket = per_model.setdefault(
                model, {"input_tokens": 0, "output_tokens": 0, "calls": 0}
            )
            for key in bucket:
                bucket[key] += counts.get(key, 0)

    pricing = load_pricing()
    cost: float | None = None
    if pricing and all(model in pricing for model in per_model):
        cost = round(sum(
            counts["input_tokens"] / 1e6 * pricing[model]["input_usd_per_mtok"]
            + counts["output_tokens"] / 1e6 * pricing[model]["output_usd_per_mtok"]
            for model, counts in per_model.items()
        ), 4)

    return {
        "calls": calls,
        "cached_calls": cached,
        "billed_calls": calls - cached,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "per_model": per_model,
        "cost_usd": cost,
        "cost_note": (
            "computed from agents/pricing.json"
            if cost is not None
            else "unknown: agents/pricing.json has no price for a model used"
        ),
    }


def run_evaluation(
    documents: list[Document],
    client: LLMClient,
    *,
    results_dir: Path = RESULTS_DIR,
    annotations_path: Path = ANNOTATIONS_FILE,
    max_words: int = 350,
    verbose: bool = True,
) -> dict:
    """Run both subagents over every document and compute the report figures.

    Nothing is released: the pipeline stops at the human checkpoint, which is
    exactly what the evaluation is meant to measure.
    """
    results_dir = Path(results_dir)
    (results_dir / "documents").mkdir(parents=True, exist_ok=True)
    (results_dir / "review").mkdir(parents=True, exist_ok=True)

    pipeline = Pipeline(client, max_words=max_words)
    records: list[DocumentRecord] = []
    usages: list[dict] = []

    for index, document in enumerate(documents, start=1):
        if verbose:
            print(
                f"[{index}/{len(documents)}] {document.id} ({document.language}, "
                f"{document.words} words)",
                flush=True,
            )
        try:
            proposal = pipeline.propose(document.id, document.text, document.language)
        except Exception as exc:                      # noqa: BLE001 - reported, not hidden
            if verbose:
                print(f"    failed: {exc}", flush=True)
            records.append(DocumentRecord(
                document_id=document.id,
                language=document.language,
                words=document.words,
                sections=0,
                failed_sections=0,
                reading_ease_before=0.0,
                reading_ease_after=0.0,
                lix_before=0.0,
                lix_after=0.0,
                grade_level_before=None,
                grade_level_after=None,
                verdict="unparseable",
                changed_sections=0,
                unparseable_sections=0,
                high_severity_issues=0,
                low_severity_issues=0,
                blocked=True,
                error=f"{type(exc).__name__}: {exc}",
            ))
            continue

        record = record_for(document, proposal)
        records.append(record)
        usages.append(proposal.usage)

        (results_dir / "documents" / f"{document.id}.json").write_text(
            json.dumps(proposal.as_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (results_dir / "review" / f"{document.id}.md").write_text(
            review_sheet(document, proposal), encoding="utf-8"
        )

        if verbose:
            print(
                f"    verdict {record.verdict}, reading ease "
                f"{record.reading_ease_before:.1f} -> {record.reading_ease_after:.1f}, "
                f"LIX {record.lix_before:.1f} -> {record.lix_after:.1f}",
                flush=True,
            )

    agreement = compare(
        {r.document_id: r.verdict for r in records},
        load_annotations(annotations_path),
    )
    summary = summarise(records, agreement=agreement, usage=_merge_usage(usages))
    summary["sources"] = [d.as_dict() for d in documents]

    (results_dir / "results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (results_dir / "summary.txt").write_text(
        format_summary(summary) + "\n", encoding="utf-8"
    )
    return summary


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m eval.run_eval",
        description="Run the evaluation suite over the public-document corpus.",
    )
    parser.add_argument("--manifest", type=Path, default=None,
                        help="corpus manifest (default: eval/corpus/manifest.json)")
    parser.add_argument("--language", choices=("fr", "en"), default=None,
                        help="evaluate one language only")
    parser.add_argument("--limit", type=int, default=None,
                        help="stop after this many documents (a quick check)")
    parser.add_argument("--partial", action="store_true",
                        help="allow a corpus with fewer than 15 documents per language")
    parser.add_argument("--model", default=None,
                        help="model identifier (default: CLAUDE_MODEL, else claude-haiku-5-5)")
    parser.add_argument("--no-cache", action="store_true",
                        help="call the API even when a cached answer exists")
    parser.add_argument("--results", type=Path, default=RESULTS_DIR,
                        help="where to write the results")
    parser.add_argument("--annotations", type=Path, default=ANNOTATIONS_FILE,
                        help="the manual annotation sheet")
    parser.add_argument("--annotation-template", action="store_true",
                        help="write an empty annotation sheet and exit")
    parser.add_argument("--overwrite-template", action="store_true",
                        help="replace an annotation sheet that already exists")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    try:
        documents = load_corpus(
            args.manifest or (EVAL_DIR / "corpus" / "manifest.json"),
            require_full=not (args.partial or args.limit or args.language),
            language=args.language,
        )
    except CorpusError as exc:
        print(f"corpus: {exc}", file=sys.stderr)
        return 2

    if args.limit:
        documents = documents[:args.limit]

    if not documents:
        print("corpus: no document to evaluate", file=sys.stderr)
        return 2

    if args.annotation_template:
        path = write_annotation_template(
            args.annotations,
            [(d.id, d.language) for d in documents],
            overwrite=args.overwrite_template,
        )
        print(f"wrote {path} with {len(documents)} empty rows")
        return 0

    try:
        client: LLMClient = AnthropicClient(model=args.model)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not args.no_cache:
        client = CachingClient(client)

    summary = run_evaluation(
        documents,
        client,
        results_dir=args.results,
        annotations_path=args.annotations,
    )
    print()
    print(format_summary(summary))
    print()
    print(f"results written to {Path(args.results).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
