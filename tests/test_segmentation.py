"""Tests for the document splitter."""

from __future__ import annotations

import pytest

from mcp_server.segmentation import Section, is_heading, split_into_sections

FRENCH_DOC = """DEMANDE DE LOGEMENT SOCIAL

Vous devez remplir ce formulaire avant le 31 mars.

Article 3 - Conditions de ressources

Le demandeur doit justifier de ressources inf\u00e9rieures au plafond.
Il doit \u00e9galement r\u00e9sider en France de mani\u00e8re stable.

2.1 Pi\u00e8ces \u00e0 fournir

Une pi\u00e8ce d'identit\u00e9. Un justificatif de domicile.
"""

ENGLISH_DOC = """# Housing Benefit decision

We have looked at your claim.

## Why we refused it

Your income is above the limit set by the regulations.

## How to appeal

Write to us within one month.
"""


def test_headings_are_recognised():
    assert is_heading("# Housing Benefit")[0]
    assert is_heading("2.1 Pi\u00e8ces \u00e0 fournir")[0]
    assert is_heading("Article 3 - Conditions")[0]
    assert is_heading("DEMANDE DE LOGEMENT SOCIAL")[0]
    assert is_heading("IV. Dispositions finales")[0]


def test_sentences_are_not_headings():
    assert not is_heading("Vous devez remplir ce formulaire avant le 31 mars.")[0]
    assert not is_heading("Your income is above the limit set by the regulations.")[0]
    assert not is_heading("")[0]
    assert not is_heading("x" * 200)[0]


def test_a_long_sentence_starting_with_article_is_not_a_heading():
    line = "Article 3 of the regulations states that the applicant must provide evidence."
    assert not is_heading(line)[0]


def test_french_document_splits_on_its_three_headings():
    sections = split_into_sections(FRENCH_DOC, max_words=100)
    assert [s.title for s in sections] == [
        "DEMANDE DE LOGEMENT SOCIAL",
        "Article 3 - Conditions de ressources",
        "2.1 Pi\u00e8ces \u00e0 fournir",
    ]


def test_markdown_document_splits_on_its_headings():
    sections = split_into_sections(ENGLISH_DOC, max_words=100)
    assert [s.title for s in sections] == [
        "Housing Benefit decision",
        "Why we refused it",
        "How to appeal",
    ]


def test_identifiers_are_stable_and_in_reading_order():
    sections = split_into_sections(FRENCH_DOC, max_words=100)
    assert [s.id for s in sections] == ["s001", "s002", "s003"]
    assert [s.start for s in sections] == sorted(s.start for s in sections)


def test_offsets_point_back_into_the_source():
    """The fact checker needs to find a passage again in the original."""
    for section in split_into_sections(FRENCH_DOC, max_words=100):
        assert section.text in FRENCH_DOC[section.start:section.end + 1]


def test_text_before_the_first_heading_becomes_its_own_section():
    doc = "This paragraph carries the decision.\n\n# Details\n\nMore text."
    sections = split_into_sections(doc, max_words=100)
    assert sections[0].title is None
    assert "carries the decision" in sections[0].text


def test_a_long_section_is_cut_into_numbered_parts():
    paragraph = " ".join(["word"] * 60) + "."
    doc = "# Title\n\n" + "\n\n".join([paragraph] * 5)
    sections = split_into_sections(doc, max_words=100)
    assert len(sections) > 1
    assert [s.part for s in sections] == list(range(1, len(sections) + 1))
    assert all(s.of_parts == len(sections) for s in sections)


def test_a_single_paragraph_over_budget_is_kept_whole():
    """Cutting inside a paragraph would hand the rewriter half a sentence."""
    doc = "# Title\n\n" + " ".join(["word"] * 500) + "."
    sections = split_into_sections(doc, max_words=100)
    assert len(sections) == 1
    assert sections[0].words >= 500


def test_no_section_is_empty():
    for doc in (FRENCH_DOC, ENGLISH_DOC):
        for section in split_into_sections(doc, max_words=100):
            assert section.text.strip()


def test_plain_text_without_any_heading_is_one_section():
    sections = split_into_sections("Just one short paragraph here.", max_words=100)
    assert len(sections) == 1
    assert sections[0].title is None


def test_invalid_budget_raises():
    with pytest.raises(ValueError):
        split_into_sections("text", max_words=0)


def test_sections_serialise_to_plain_dicts():
    """The MCP server returns JSON, so every field must survive asdict()."""
    section = split_into_sections(ENGLISH_DOC, max_words=100)[0]
    data = section.as_dict()
    assert set(data) == {
        "id", "title", "text", "start", "end", "words", "part", "of_parts",
    }
    assert isinstance(section, Section)
