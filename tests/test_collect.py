"""Tests for the corpus collector.

The collector decides what text ends up being measured, so its extraction
rules are tested on markup that looks like each site's, and never over the
network. A rule that quietly starts collecting a navigation menu, or that
quietly collects nothing, would move every figure in the results table, so
both cases are made to raise instead.
"""

from __future__ import annotations

import json

import pytest

from eval import collect as collector
from eval.corpus import load_corpus

GOVUK_PAGE = """
<html><head><title>Housing Benefit: eligibility - GOV.UK</title></head>
<body>
  <nav class="govuk-breadcrumbs"><a href="/">Home</a><a href="/benefits">Benefits</a></nav>
  <script>var tracking = 1;</script>
  <main id="content">
    <div data-module="govspeak" class="gem-c-govspeak govuk-!-margin-bottom-8">
      <p>You could get Housing Benefit to help with rent.</p>
      <ul><li>you are on a low income</li><li>you pay rent</li></ul>
      <p>You must claim within 28 days.</p>
    </div>
    <div class="gem-c-feedback">
      <p>Is this page useful?</p><p>Report a problem with this page</p>
    </div>
  </main>
  <footer class="govuk-footer"><p>All content is available under the OGL v3.0</p></footer>
</body></html>
"""

SERVICE_PUBLIC_PAGE = """
<html><head><title>Domiciliation | Service Public</title></head>
<body>
  <nav class="sp-breadcrumb"><a href="/">Accueil</a></nav>
  <div class="sp-intro-content"><p>Vous pouvez beneficier d'une domiciliation.</p></div>
  <div class="sp-chapter-content">
    <p>Vous etes sans domicile stable: titleContent.</p>
    <p>La demande est faite aupres du centre communal d'action sociale.</p>
    <div class="sp-link fr-mb-1w"><a href="/F123">Voir la fiche liee</a></div>
  </div>
  <div class="sp-notation-btn"><button>Cette page vous a-t-elle ete utile ?</button></div>
</body></html>
"""


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

def test_a_govuk_page_keeps_the_content_and_drops_the_furniture():
    text, title = collector.extract_text(GOVUK_PAGE, "https://www.gov.uk/housing-benefit/eligibility")

    assert title == "Housing Benefit: eligibility"
    assert "You could get Housing Benefit to help with rent." in text
    assert "you are on a low income" in text
    assert "You must claim within 28 days." in text

    assert "Home" not in text.split()
    assert "tracking" not in text
    assert "Is this page useful?" not in text
    assert "Report a problem" not in text
    assert "OGL" not in text


def test_a_service_public_page_keeps_the_content_and_drops_the_tooltip_placeholder():
    text, title = collector.extract_text(
        SERVICE_PUBLIC_PAGE, "https://www.service-public.fr/particuliers/vosdroits/F17317"
    )

    assert title == "Domiciliation"
    assert "Vous pouvez beneficier d'une domiciliation." in text
    assert "centre communal d'action sociale" in text

    # The placeholder would otherwise be counted as a word and move every score.
    assert "titleContent" not in text
    assert "Vous etes sans domicile stable." in text
    assert "Voir la fiche liee" not in text
    assert "utile" not in text


def test_an_unknown_site_is_refused_rather_than_guessed():
    with pytest.raises(ValueError, match="no extraction rule"):
        collector.extract_text("<html><body><p>Hello</p></body></html>",
                               "https://example.org/page")


def test_a_rule_that_matches_nothing_raises():
    changed_markup = "<html><body><div class='brand-new-layout'><p>Text</p></div></body></html>"

    with pytest.raises(ValueError, match="matched nothing"):
        collector.extract_text(changed_markup, "https://www.gov.uk/housing-benefit")


def test_paragraphs_are_kept_apart():
    text, _ = collector.extract_text(GOVUK_PAGE, "https://www.gov.uk/housing-benefit/eligibility")

    lines = [line for line in text.split("\n") if line]
    assert "You could get Housing Benefit to help with rent." in lines
    assert "you pay rent" in lines


# --------------------------------------------------------------------------
# The word cap
# --------------------------------------------------------------------------

def test_the_cap_keeps_whole_paragraphs():
    text = "one two three four five\n\nsix seven eight nine ten\n\neleven twelve"

    capped, was_capped = collector.cap_words(text, 7)

    assert was_capped is True
    assert capped == "one two three four five"


def test_a_short_document_is_not_capped():
    text = "one two three"

    capped, was_capped = collector.cap_words(text, 900)

    assert was_capped is False
    assert capped == text


def test_no_cap_at_all():
    text = "one two three four"
    assert collector.cap_words(text, None) == (text, False)


def test_the_first_paragraph_is_kept_even_when_it_is_longer_than_the_cap():
    text = "a b c d e f g h i j\n\nsecond paragraph"

    capped, was_capped = collector.cap_words(text, 3)

    assert was_capped is True
    assert capped.startswith("a b c")


# --------------------------------------------------------------------------
# A whole collection run
# --------------------------------------------------------------------------

def _write_sources(tmp_path, entries: list[dict]):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps({"sources": entries}, ensure_ascii=False), encoding="utf-8")
    return path


def test_a_collection_run_writes_the_text_and_a_manifest_the_loader_accepts(tmp_path, monkeypatch):
    sources = _write_sources(tmp_path, [
        {
            "id": "en-01-housing",
            "language": "en",
            "publisher": "Government Digital Service (GOV.UK)",
            "source_url": "https://www.gov.uk/housing-benefit/eligibility",
            "licence": "Open Government Licence v3.0",
            "licence_url": "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
        },
    ])
    manifest = tmp_path / "corpus" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"schema_version": 1, "documents": []}), encoding="utf-8")

    monkeypatch.setattr(collector, "fetch", lambda url, **kwargs: GOVUK_PAGE)
    monkeypatch.setattr(collector, "MIN_WORDS", 5)

    result = collector.collect(
        sources, manifest, tmp_path / "corpus", pause=0, verbose=False
    )

    assert result.written == ["en-01-housing"]
    assert (tmp_path / "corpus" / "en" / "en-01-housing.txt").is_file()

    documents = load_corpus(manifest)
    assert len(documents) == 1
    assert documents[0].title == "Housing Benefit: eligibility"
    assert documents[0].licence == "Open Government Licence v3.0"
    assert documents[0].retrieved_on
    assert "28 days" in documents[0].text


def test_a_page_that_yields_almost_no_text_is_a_failure_not_a_document(tmp_path, monkeypatch):
    sources = _write_sources(tmp_path, [
        {
            "id": "en-02-thin",
            "language": "en",
            "publisher": "Government Digital Service (GOV.UK)",
            "source_url": "https://www.gov.uk/vehicle-tax",
            "licence": "Open Government Licence v3.0",
            "licence_url": "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
        },
    ])
    manifest = tmp_path / "corpus" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"schema_version": 1, "documents": []}), encoding="utf-8")

    thin = '<html><body><div class="gem-c-govspeak"><p>Pay now.</p></div></body></html>'
    monkeypatch.setattr(collector, "fetch", lambda url, **kwargs: thin)

    result = collector.collect(
        sources, manifest, tmp_path / "corpus", pause=0, verbose=False
    )

    assert result.written == []
    assert result.failed and "words extracted" in result.failed[0][1]
    assert not (tmp_path / "corpus" / "en" / "en-02-thin.txt").exists()
    assert json.loads(manifest.read_text(encoding="utf-8"))["documents"] == []


def test_a_document_already_collected_is_not_fetched_again(tmp_path, monkeypatch):
    sources = _write_sources(tmp_path, [
        {
            "id": "en-01-housing",
            "language": "en",
            "publisher": "Government Digital Service (GOV.UK)",
            "source_url": "https://www.gov.uk/housing-benefit/eligibility",
            "licence": "Open Government Licence v3.0",
            "licence_url": "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
        },
    ])
    manifest = tmp_path / "corpus" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"schema_version": 1, "documents": []}), encoding="utf-8")
    target = tmp_path / "corpus" / "en" / "en-01-housing.txt"
    target.parent.mkdir(parents=True)
    target.write_text("already here\n", encoding="utf-8")

    calls: list[str] = []

    def _fetch(url, **kwargs):
        calls.append(url)
        return GOVUK_PAGE

    monkeypatch.setattr(collector, "fetch", _fetch)

    result = collector.collect(
        sources, manifest, tmp_path / "corpus", pause=0, verbose=False
    )

    assert calls == []
    assert result.skipped == ["en-01-housing"]
    assert target.read_text(encoding="utf-8") == "already here\n"


def test_the_corpus_in_the_repository_is_complete_and_citable():
    """The 30 documents must stay loadable, with a source for each."""
    documents = load_corpus(require_full=True)

    assert len(documents) == 30
    assert sum(1 for d in documents if d.language == "fr") == 15
    assert sum(1 for d in documents if d.language == "en") == 15
    for document in documents:
        assert document.source_url.startswith("https://")
        assert document.licence
        assert document.words >= 120, f"{document.id} is too short to measure"
