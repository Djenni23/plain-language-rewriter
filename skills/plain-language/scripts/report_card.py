"""Print a before/after plain-language report card for one pair of files.

This is the helper script the plain-language skill refers to. It uses the same
functions the MCP server exposes, so the numbers it prints are the numbers the
evaluation reports.

Usage, from the repository root:

    python skills/plain-language/scripts/report_card.py ORIGINAL REWRITE --lang fr
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server.readability import readability  # noqa: E402
from mcp_server.rules import check_rules        # noqa: E402


def _row(label: str, before, after, better: str) -> str:
    """Format one metric row, marking whether the rewrite moved it the right way."""
    if before is None or after is None:
        return f"  {label:<24} {'n/a':>10} {'n/a':>10}"
    delta = after - before
    if abs(delta) < 1e-9:
        mark = "="
    elif (delta > 0) == (better == "up"):
        mark = "+"
    else:
        mark = "-"
    return f"  {label:<24} {before:>10.2f} {after:>10.2f} {delta:>+9.2f}  {mark}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="file holding the original text")
    parser.add_argument("rewrite", type=Path, help="file holding the plain-language version")
    parser.add_argument("--lang", choices=["fr", "en"], required=True)
    args = parser.parse_args(argv)

    for path in (args.original, args.rewrite):
        if not path.is_file():
            parser.error(f"no such file: {path}")

    original = args.original.read_text(encoding="utf-8")
    rewrite = args.rewrite.read_text(encoding="utf-8")

    before = readability(original, args.lang)
    after = readability(rewrite, args.lang)

    print(f"\nPlain-language report card  [{args.lang}]")
    print(f"  original: {args.original}")
    print(f"  rewrite : {args.rewrite}\n")
    print(f"  {'metric':<24} {'before':>10} {'after':>10} {'change':>10}")
    print("  " + "-" * 58)
    print(_row("reading ease", before.reading_ease, after.reading_ease, "up"))
    print(_row("LIX", before.lix, after.lix, "down"))
    if args.lang == "en":
        print(_row("grade level", before.grade_level, after.grade_level, "down"))
        print(_row("Gunning Fog", before.gunning_fog, after.gunning_fog, "down"))
    print(_row("words per sentence", before.words_per_sentence, after.words_per_sentence, "down"))
    print(_row("words", float(before.words), float(after.words), "down"))

    print("\n  rule findings")
    for label, text in (("original", original), ("rewrite ", rewrite)):
        findings = check_rules(text, args.lang)
        counts: dict[str, int] = {}
        for finding in findings:
            counts[finding.rule] = counts.get(finding.rule, 0) + 1
        summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"
        print(f"    {label}: {len(findings):>3}  ({summary})")

    print(
        "\n  Readability says nothing about meaning. A rewrite is not finished "
        "\n  until the fact checker has compared it with the original and a "
        "\n  human has approved it.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
