"""Agreement between the fact checker and a human reader.

The assignment asks for the agreement between the automatic fact checker and
my own manual check on a sample of at least ten documents. Reporting the raw
percentage alone would flatter the system: when most documents fall in the
same class, two judges who never look at each other still agree most of the
time. Cohen's kappa corrects for that chance agreement.

    Cohen, J. (1960). A Coefficient of Agreement for Nominal Scales.
    Educational and Psychological Measurement, 20(1), 37-46.
    https://doi.org/10.1177/001316446002000104

The scale used to describe a kappa value in the report is the one proposed by

    Landis, J. R. and Koch, G. G. (1977). The Measurement of Observer
    Agreement for Categorical Data. Biometrics, 33(1), 159-174.
    https://doi.org/10.2307/2529310

Both are in ``report/references.bib``. The manual labels live in
``eval/annotations/manual_review.csv`` and are written by hand, one line per
document; nothing in this project generates them.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "LABELS",
    "AnnotationError",
    "AgreementReport",
    "cohens_kappa",
    "compare",
    "load_annotations",
    "write_annotation_template",
    "interpret_kappa",
]

# The manual check answers one question per document: did the rewrite change
# what the document means? Two labels, so that a human judgement stays a
# judgement a person can actually make consistently.
LABELS = ("faithful", "changed")

ANNOTATION_FIELDS = ("document_id", "language", "human_verdict", "note")


class AnnotationError(ValueError):
    """The manual annotation file cannot be used as it stands."""


def interpret_kappa(kappa: float) -> str:
    """The Landis and Koch (1977) description of a kappa value."""
    if kappa < 0.00:
        return "poor"
    if kappa <= 0.20:
        return "slight"
    if kappa <= 0.40:
        return "fair"
    if kappa <= 0.60:
        return "moderate"
    if kappa <= 0.80:
        return "substantial"
    return "almost perfect"


def cohens_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for a list of (judge A, judge B) label pairs.

    Returns ``None`` when kappa is not defined: with no pairs at all, or when
    both judges put every document in the same single class, which makes the
    expected agreement 1 and the formula a division by zero. Reporting 1.0 or
    0.0 in that case would be an invented figure.
    """
    n = len(pairs)
    if n == 0:
        return None

    labels = sorted({label for pair in pairs for label in pair})
    observed = sum(1 for a, b in pairs if a == b) / n

    expected = 0.0
    for label in labels:
        p_a = sum(1 for a, _ in pairs if a == label) / n
        p_b = sum(1 for _, b in pairs if b == label) / n
        expected += p_a * p_b

    if abs(1.0 - expected) < 1e-12:
        return None
    return (observed - expected) / (1.0 - expected)


@dataclass(frozen=True)
class AgreementReport:
    """What the report states about the manual check."""

    n: int
    observed_agreement: float
    kappa: float | None
    confusion: dict[str, dict[str, int]]
    disagreements: list[dict]
    missing_annotations: list[str]
    unknown_annotations: list[str]

    @property
    def meets_requirement(self) -> bool:
        """The assignment asks for a sample of at least ten documents."""
        return self.n >= 10

    def as_dict(self) -> dict:
        return {
            "documents_compared": self.n,
            "meets_minimum_of_10": self.meets_requirement,
            "observed_agreement": round(self.observed_agreement, 4),
            "cohens_kappa": None if self.kappa is None else round(self.kappa, 4),
            "kappa_interpretation": (
                None if self.kappa is None else interpret_kappa(self.kappa)
            ),
            "kappa_note": (
                None if self.kappa is not None
                else "kappa is undefined: both judges used a single label, or "
                     "no document was annotated"
            ),
            "confusion_matrix": self.confusion,
            "disagreements": self.disagreements,
            "documents_without_annotation": self.missing_annotations,
            "annotations_without_a_result": self.unknown_annotations,
        }

    def as_text(self) -> str:
        lines = [
            f"Documents compared: {self.n}"
            + ("" if self.meets_requirement else "  (fewer than the 10 required)"),
            f"Observed agreement: {self.observed_agreement:.1%}",
        ]
        if self.kappa is None:
            lines.append("Cohen's kappa:      undefined (a single label was used)")
        else:
            lines.append(
                f"Cohen's kappa:      {self.kappa:.3f} ({interpret_kappa(self.kappa)})"
            )
        lines.append("")
        lines.append("                 human: faithful   human: changed")
        for row in LABELS:
            cells = "".join(
                f"{self.confusion.get(row, {}).get(col, 0):>17}" for col in LABELS
            )
            lines.append(f"checker {row:<9}{cells}")
        if self.disagreements:
            lines.append("")
            lines.append("Disagreements:")
            for item in self.disagreements:
                lines.append(
                    f"  {item['document_id']}: checker said {item['checker']}, "
                    f"I said {item['human']}"
                    + (f" - {item['note']}" if item.get("note") else "")
                )
        return "\n".join(lines)


def load_annotations(path: Path) -> dict[str, dict[str, str]]:
    """Read the manual labels, keyed by document id.

    Raises rather than skipping a bad line: a silently dropped annotation
    would change the reported kappa without anyone noticing.
    """
    path = Path(path)
    if not path.is_file():
        return {}

    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            return {}
        missing = [f for f in ("document_id", "human_verdict") if f not in reader.fieldnames]
        if missing:
            raise AnnotationError(
                f"{path} must have the columns " + ", ".join(ANNOTATION_FIELDS)
            )

        annotations: dict[str, dict[str, str]] = {}
        for line_number, row in enumerate(reader, start=2):
            doc_id = (row.get("document_id") or "").strip()
            verdict = (row.get("human_verdict") or "").strip().lower()
            if not doc_id:
                continue
            if not verdict:
                continue          # a line left blank is simply not annotated yet
            if verdict not in LABELS:
                raise AnnotationError(
                    f"{path}, line {line_number}: human_verdict must be "
                    f"{' or '.join(LABELS)}, got {verdict!r}"
                )
            if doc_id in annotations:
                raise AnnotationError(f"{path}: {doc_id} is annotated twice")
            annotations[doc_id] = {
                "human_verdict": verdict,
                "note": (row.get("note") or "").strip(),
                "language": (row.get("language") or "").strip(),
            }
    return annotations


def write_annotation_template(
    path: Path,
    documents: list[tuple[str, str]],
    *,
    overwrite: bool = False,
) -> Path:
    """Write an empty annotation sheet, one line per document.

    ``documents`` is a list of (document_id, language). The verdict column is
    left empty on purpose: it is mine to fill in, after reading the original
    and the rewrite side by side. Refuses to overwrite work already done.
    """
    path = Path(path)
    if path.exists() and not overwrite:
        raise AnnotationError(
            f"{path} already exists; pass overwrite=True to replace it "
            "(this would delete annotations already written)"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ANNOTATION_FIELDS)
        writer.writeheader()
        for doc_id, language in documents:
            writer.writerow({
                "document_id": doc_id,
                "language": language,
                "human_verdict": "",
                "note": "",
            })
    return path


def compare(
    checker_verdicts: dict[str, str],
    annotations: dict[str, dict[str, str]],
) -> AgreementReport:
    """Compare the fact checker's verdict with the human one, document by document.

    Only documents that carry both a result and an annotation are counted.
    Documents annotated but not run, and documents run but not annotated, are
    listed separately so the report can say exactly what the sample was.
    """
    pairs: list[tuple[str, str]] = []
    confusion = {row: {col: 0 for col in LABELS} for row in LABELS}
    disagreements: list[dict] = []

    for doc_id in sorted(set(checker_verdicts) & set(annotations)):
        checker = checker_verdicts[doc_id]
        human = annotations[doc_id]["human_verdict"]
        if checker not in LABELS:
            # "unparseable" is a failure of the checker, not a verdict about
            # the text. It is reported as a failure, never folded into kappa.
            continue
        pairs.append((checker, human))
        confusion[checker][human] += 1
        if checker != human:
            disagreements.append({
                "document_id": doc_id,
                "checker": checker,
                "human": human,
                "note": annotations[doc_id].get("note", ""),
            })

    observed = (
        sum(1 for a, b in pairs if a == b) / len(pairs) if pairs else 0.0
    )

    return AgreementReport(
        n=len(pairs),
        observed_agreement=observed,
        kappa=cohens_kappa(pairs),
        confusion=confusion,
        disagreements=disagreements,
        missing_annotations=sorted(set(checker_verdicts) - set(annotations)),
        unknown_annotations=sorted(set(annotations) - set(checker_verdicts)),
    )
