"""Tests for the evaluation suite.

The suite is what the report's numbers come from, so its own arithmetic is
tested here: the corpus loader refuses material that could not be cited, the
agreement statistic is checked against a case computed by hand, and the
meaning-change rate is checked on records built on purpose, including the
awkward ones (an unparseable answer, a document that got harder to read).

Nothing here calls the API. The two subagents run against ``ScriptedClient``.
"""

from __future__ import annotations

import json

import pytest

from agents.client import ScriptedClient
from eval.agreement import (
    AnnotationError,
    cohens_kappa,
    compare,
    interpret_kappa,
    load_annotations,
    write_annotation_template,
)
from eval.corpus import CorpusError, load_corpus
from eval.metrics import DocumentRecord, format_summary, summarise
from eval.run_eval import run_evaluation


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _entry(doc_id: str, language: str, **overrides) -> dict:
    entry = {
        "id": doc_id,
        "language": language,
        "title": f"Title of {doc_id}",
        "publisher": "A public administration",
        "source_url": f"https://example.gov/{doc_id}",
        "licence": "Open Government Licence v3.0",
        "licence_url": "https://example.gov/licence",
        "retrieved_on": "2026-12-26",
        "file": f"{language}/{doc_id}.txt",
    }
    entry.update(overrides)
    return entry


def make_corpus(tmp_path, documents: list[tuple[str, str, str]]):
    """Write a corpus directory and its manifest; return the manifest path."""
    corpus = tmp_path / "corpus"
    for language in ("fr", "en"):
        (corpus / language).mkdir(parents=True, exist_ok=True)

    entries = []
    for doc_id, language, text in documents:
        (corpus / language / f"{doc_id}.txt").write_text(text, encoding="utf-8")
        entries.append(_entry(doc_id, language))

    manifest = corpus / "manifest.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "documents": entries}, ensure_ascii=False),
        encoding="utf-8",
    )
    return manifest


EN_TEXT = (
    "Notice of decision\n\n"
    "The authority has determined that the applicant is not eligible for the "
    "housing allowance in respect of the aforementioned period. An appeal "
    "against this determination must be submitted within 28 days of the date "
    "of this notice."
)

FR_TEXT = (
    "Avis de decision\n\n"
    "Il est porte a la connaissance du demandeur que sa demande d'allocation "
    "de logement fait l'objet d'un rejet. Un recours peut etre forme dans un "
    "delai de 28 jours a compter de la notification du present avis."
)

FAITHFUL_JSON = '{"verdict": "faithful", "issues": []}'


# --------------------------------------------------------------------------
# The corpus loader
# --------------------------------------------------------------------------

def test_loads_documents_with_their_sources(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT), ("fr-01", "fr", FR_TEXT)])

    documents = load_corpus(manifest)

    assert [d.id for d in documents] == ["en-01", "fr-01"]
    assert documents[0].words > 0
    assert "example.gov" in documents[0].citation()
    assert "retrieved 2026-12-26" in documents[0].citation()


def test_one_language_can_be_selected(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT), ("fr-01", "fr", FR_TEXT)])

    assert [d.id for d in load_corpus(manifest, language="fr")] == ["fr-01"]


@pytest.mark.parametrize("field", ["licence", "source_url", "publisher", "retrieved_on"])
def test_a_document_without_its_source_is_refused(tmp_path, field):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["documents"][0][field] = ""
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(CorpusError, match=field):
        load_corpus(manifest)


def test_a_source_that_is_not_a_url_is_refused(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["documents"][0]["source_url"] = "copied from a leaflet"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(CorpusError, match="source_url must be a URL"):
        load_corpus(manifest)


def test_a_retrieval_date_that_is_not_a_date_is_refused(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["documents"][0]["retrieved_on"] = "last week"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(CorpusError, match="YYYY-MM-DD"):
        load_corpus(manifest)


def test_duplicate_identifiers_are_refused(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["documents"].append(_entry("en-01", "en"))
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(CorpusError, match="duplicate"):
        load_corpus(manifest)


def test_a_missing_file_is_refused(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    (tmp_path / "corpus" / "en" / "en-01.txt").unlink()

    with pytest.raises(CorpusError, match="no such file"):
        load_corpus(manifest)


def test_an_empty_document_is_refused(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    (tmp_path / "corpus" / "en" / "en-01.txt").write_text("   \n", encoding="utf-8")

    with pytest.raises(CorpusError, match="empty"):
        load_corpus(manifest)


def test_require_full_counts_fifteen_per_language(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT), ("fr-01", "fr", FR_TEXT)])

    load_corpus(manifest)                                  # fine while building
    with pytest.raises(CorpusError, match="asks for 15"):
        load_corpus(manifest, require_full=True)


def test_the_projects_own_manifest_is_valid():
    """The manifest in the repository must always parse, even while empty."""
    load_corpus()


# --------------------------------------------------------------------------
# Agreement
# --------------------------------------------------------------------------

def test_cohens_kappa_matches_a_case_computed_by_hand():
    # 10 documents: 5 agreed faithful, 3 agreed changed, 2 disagreed.
    # observed = 0.80; expected = 0.6*0.6 + 0.4*0.4 = 0.52
    # kappa = (0.80 - 0.52) / (1 - 0.52) = 0.28 / 0.48 = 0.58333...
    pairs = (
        [("faithful", "faithful")] * 5
        + [("changed", "changed")] * 3
        + [("faithful", "changed"), ("changed", "faithful")]
    )

    assert cohens_kappa(pairs) == pytest.approx(0.28 / 0.48)
    assert interpret_kappa(cohens_kappa(pairs)) == "moderate"


def test_kappa_is_undefined_rather_than_one_when_a_single_label_is_used():
    assert cohens_kappa([("faithful", "faithful")] * 10) is None
    assert cohens_kappa([]) is None


def test_perfect_and_opposite_agreement():
    pairs = [("faithful", "faithful")] * 5 + [("changed", "changed")] * 5
    assert cohens_kappa(pairs) == pytest.approx(1.0)

    opposite = [("faithful", "changed")] * 5 + [("changed", "faithful")] * 5
    assert cohens_kappa(opposite) == pytest.approx(-1.0)


def test_compare_counts_only_documents_that_have_both_verdicts():
    checker = {"d1": "faithful", "d2": "changed", "d3": "faithful"}
    annotations = {
        "d1": {"human_verdict": "faithful", "note": ""},
        "d2": {"human_verdict": "faithful", "note": "the deadline is still there"},
        "d4": {"human_verdict": "changed", "note": ""},
    }

    report = compare(checker, annotations)

    assert report.n == 2
    assert report.observed_agreement == pytest.approx(0.5)
    assert report.missing_annotations == ["d3"]
    assert report.unknown_annotations == ["d4"]
    assert report.disagreements[0]["document_id"] == "d2"
    assert report.disagreements[0]["note"] == "the deadline is still there"
    assert report.meets_requirement is False


def test_an_unparseable_verdict_is_not_folded_into_the_agreement():
    checker = {"d1": "faithful", "d2": "unparseable"}
    annotations = {
        "d1": {"human_verdict": "faithful", "note": ""},
        "d2": {"human_verdict": "changed", "note": ""},
    }

    report = compare(checker, annotations)

    assert report.n == 1
    assert report.confusion["faithful"]["faithful"] == 1


def test_annotations_are_read_and_bad_ones_stop_the_run(tmp_path):
    path = tmp_path / "manual_review.csv"
    path.write_text(
        "document_id,language,human_verdict,note\n"
        "d1,en,faithful,\n"
        "d2,fr,changed,the amount moved\n"
        "d3,en,,not read yet\n",
        encoding="utf-8",
    )

    annotations = load_annotations(path)
    assert set(annotations) == {"d1", "d2"}
    assert annotations["d2"]["note"] == "the amount moved"

    path.write_text(
        "document_id,language,human_verdict,note\nd1,en,probably fine,\n",
        encoding="utf-8",
    )
    with pytest.raises(AnnotationError, match="faithful or changed"):
        load_annotations(path)


def test_the_template_refuses_to_overwrite_finished_work(tmp_path):
    path = tmp_path / "manual_review.csv"
    write_annotation_template(path, [("d1", "en"), ("d2", "fr")])

    assert "d1,en,," in path.read_text(encoding="utf-8")
    with pytest.raises(AnnotationError, match="already exists"):
        write_annotation_template(path, [("d1", "en")])

    write_annotation_template(path, [("d3", "fr")], overwrite=True)
    assert "d3" in path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def _record(doc_id: str, language: str, **overrides) -> DocumentRecord:
    values = dict(
        document_id=doc_id,
        language=language,
        words=100,
        sections=2,
        failed_sections=0,
        reading_ease_before=30.0,
        reading_ease_after=50.0,
        lix_before=55.0,
        lix_after=40.0,
        grade_level_before=14.0,
        grade_level_after=9.0,
        verdict="faithful",
        changed_sections=0,
        unparseable_sections=0,
        high_severity_issues=0,
        low_severity_issues=0,
    )
    values.update(overrides)
    return DocumentRecord(**values)


def test_the_meaning_change_rate_excludes_unparseable_answers():
    records = [
        _record("d1", "en"),
        _record("d2", "en", verdict="changed", changed_sections=1,
                high_severity_issues=1, blocked=True,
                issues_by_type={"dropped": 1}, issues_by_source={"python": 1}),
        _record("d3", "fr", verdict="unparseable", unparseable_sections=1, blocked=True),
    ]

    summary = summarise(records)
    meaning = summary["meaning"]["all"]

    # Two usable verdicts, one of them changed: the rate is 1/2, not 1/3.
    assert meaning["documents_with_a_usable_verdict"] == 2
    assert meaning["documents_excluded_as_unparseable"] == 1
    assert meaning["document_meaning_change_rate"] == pytest.approx(0.5)
    assert meaning["documents_blocked_at_the_checkpoint"] == 2
    assert meaning["issues_by_source"] == {"python": 1}


def test_readability_is_reported_per_language_and_counts_the_documents():
    records = [_record("d1", "en"), _record("d2", "fr"), _record("d3", "fr")]

    summary = summarise(records)

    assert summary["corpus"] == {
        "documents": 3, "documents_fr": 2, "documents_en": 1,
        "words": 300, "sections": 6,
    }
    assert summary["readability"]["fr"]["documents"] == 2
    assert summary["readability"]["all"]["reading_ease"]["delta_mean"] == pytest.approx(20.0)
    assert summary["readability"]["all"]["lix"]["delta_mean"] == pytest.approx(-15.0)
    assert summary["readability"]["all"]["easier_on_both_measures"] == 3


def test_a_document_that_got_harder_is_reported_as_a_failure():
    records = [
        _record("d1", "en"),
        _record("d2", "en", reading_ease_after=20.0, lix_after=60.0),
    ]

    summary = summarise(records)

    assert summary["readability"]["all"]["easier_on_both_measures"] == 1
    assert summary["failures"]["documents_not_easier_on_both_measures"] == ["d2"]


def test_the_summary_is_printable_with_no_documents_at_all():
    text = format_summary(summarise([]))
    assert "0 documents" in text


# --------------------------------------------------------------------------
# The whole run
# --------------------------------------------------------------------------

def test_a_full_run_writes_results_and_review_sheets(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT), ("en-02", "en", EN_TEXT)])
    documents = load_corpus(manifest)

    good_rewrite = (
        "Notice of decision\n\n"
        "You cannot get the housing allowance for this period. "
        "You can appeal. You must appeal within 28 days of the date on this letter."
    )
    rewrite_that_drops_the_deadline = (
        "Notice of decision\n\n"
        "You cannot get the housing allowance for this period. "
        "You can appeal within the usual time limit."
    )
    client = ScriptedClient([
        good_rewrite, FAITHFUL_JSON,
        rewrite_that_drops_the_deadline, FAITHFUL_JSON,
    ])

    summary = run_evaluation(
        documents,
        client,
        results_dir=tmp_path / "results",
        annotations_path=tmp_path / "missing.csv",
        verbose=False,
    )

    assert summary["corpus"]["documents"] == 2
    verdicts = {d["document_id"]: d["verdict"] for d in summary["documents"]}
    assert verdicts["en-01"] == "faithful"
    # The model called it faithful; the deterministic check caught the deadline.
    assert verdicts["en-02"] == "changed"
    assert summary["meaning"]["all"]["issues_by_source"] == {"python": 1}
    assert summary["meaning"]["all"]["documents_blocked_at_the_checkpoint"] == 1

    assert (tmp_path / "results" / "results.json").is_file()
    assert (tmp_path / "results" / "summary.txt").is_file()
    sheet = (tmp_path / "results" / "review" / "en-01.md").read_text(encoding="utf-8")
    assert "### Original" in sheet and "### Rewrite" in sheet
    assert "28 days" in sheet
    # The sources are stored with the results, so the report can cite them.
    assert summary["sources"][0]["source_url"].startswith("https://")


def test_a_run_reports_the_agreement_when_annotations_exist(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    documents = load_corpus(manifest)
    annotations = tmp_path / "manual_review.csv"
    annotations.write_text(
        "document_id,language,human_verdict,note\nen-01,en,faithful,\n",
        encoding="utf-8",
    )

    client = ScriptedClient(["A short rewrite that keeps the 28 days.", FAITHFUL_JSON])
    summary = run_evaluation(
        documents, client,
        results_dir=tmp_path / "results",
        annotations_path=annotations,
        verbose=False,
    )

    agreement = summary["agreement_with_manual_check"]
    assert agreement["documents_compared"] == 1
    assert agreement["observed_agreement"] == 1.0
    assert agreement["meets_minimum_of_10"] is False
    assert agreement["cohens_kappa"] is None          # one label only


def test_a_document_that_crashes_is_recorded_rather_than_lost(tmp_path):
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    documents = load_corpus(manifest)

    client = ScriptedClient(["", FAITHFUL_JSON])      # the rewriter returns nothing

    summary = run_evaluation(
        documents, client,
        results_dir=tmp_path / "results",
        annotations_path=tmp_path / "missing.csv",
        verbose=False,
    )

    assert summary["failures"]["failed_sections"] == 1
    assert summary["documents"][0]["verdict"] == "unparseable"
    assert summary["documents"][0]["blocked_at_checkpoint"] is True


def test_the_run_never_releases_a_document(tmp_path):
    """The evaluation measures the system; it must not publish anything."""
    manifest = make_corpus(tmp_path, [("en-01", "en", EN_TEXT)])
    documents = load_corpus(manifest)
    client = ScriptedClient(["A rewrite that keeps the 28 days.", FAITHFUL_JSON])

    run_evaluation(
        documents, client,
        results_dir=tmp_path / "results",
        annotations_path=tmp_path / "missing.csv",
        verbose=False,
    )

    assert not (tmp_path / "results" / "released").exists()
    assert not list(tmp_path.glob("**/released"))
