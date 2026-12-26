"""The evaluation corpus: 30 public documents, 15 French and 15 English.

Every document carries its source: publisher, URL, licence and the date it was
retrieved. The loader refuses a corpus where any of that is missing, because a
document whose licence or origin cannot be named must not appear in the
results table of the report.

The documents themselves are plain UTF-8 text, one file per document, stored
under ``eval/corpus/fr`` and ``eval/corpus/en``. Keeping the text in the
repository is what makes the evaluation reproducible by the instructor: a URL
alone would not be, since public administrations rewrite their pages.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from mcp_server.readability import Language

__all__ = ["Document", "CorpusError", "load_corpus", "CORPUS_DIR", "DEFAULT_MANIFEST"]

CORPUS_DIR = Path(__file__).resolve().parent / "corpus"
DEFAULT_MANIFEST = CORPUS_DIR / "manifest.json"

REQUIRED_PER_LANGUAGE = 15

_REQUIRED_FIELDS = (
    "id", "language", "title", "publisher", "source_url",
    "licence", "licence_url", "retrieved_on", "file",
)


class CorpusError(ValueError):
    """The corpus or its manifest is not usable as evaluation material."""


@dataclass(frozen=True)
class Document:
    """One public document, with everything needed to cite it."""

    id: str
    language: Language
    title: str
    publisher: str
    source_url: str
    licence: str
    licence_url: str
    retrieved_on: str
    path: Path
    text: str
    relative_file: str
    notes: str = ""

    @property
    def words(self) -> int:
        from mcp_server.readability import split_words
        return len(split_words(self.text))

    def citation(self) -> str:
        """The line the report and the README print as the source."""
        return (
            f"{self.publisher}. {self.title}. {self.source_url} "
            f"(retrieved {self.retrieved_on}, {self.licence})"
        )

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "language": self.language,
            "title": self.title,
            "publisher": self.publisher,
            "source_url": self.source_url,
            "licence": self.licence,
            "licence_url": self.licence_url,
            "retrieved_on": self.retrieved_on,
            "file": self.relative_file,
            "words": self.words,
            "notes": self.notes,
        }


def _check_entry(entry: dict, index: int) -> None:
    missing = [f for f in _REQUIRED_FIELDS if not str(entry.get(f, "")).strip()]
    if missing:
        raise CorpusError(
            f"document #{index + 1} ({entry.get('id', 'no id')}) is missing: "
            + ", ".join(missing)
        )
    if entry["language"] not in ("fr", "en"):
        raise CorpusError(
            f"{entry['id']}: language must be 'fr' or 'en', got {entry['language']!r}"
        )
    if not str(entry["source_url"]).startswith(("http://", "https://")):
        raise CorpusError(f"{entry['id']}: source_url must be a URL")
    try:
        date.fromisoformat(str(entry["retrieved_on"]))
    except ValueError as exc:
        raise CorpusError(
            f"{entry['id']}: retrieved_on must be a date written as YYYY-MM-DD"
        ) from exc


def load_corpus(
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    require_full: bool = False,
    language: Language | None = None,
) -> list[Document]:
    """Load every document the manifest lists.

    ``require_full`` makes the loader insist on the 15 French and 15 English
    documents the assignment asks for. The evaluation command uses it; the
    tests and a partial run do not, so the harness can be built and exercised
    before the corpus is complete.
    """
    manifest_path = Path(manifest_path)
    if not manifest_path.is_file():
        raise CorpusError(f"no manifest at {manifest_path}")

    corpus_dir = manifest_path.parent.resolve()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = data.get("documents")
    if not isinstance(entries, list):
        raise CorpusError(f"{manifest_path} has no 'documents' list")

    documents: list[Document] = []
    seen: set[str] = set()

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise CorpusError(f"document #{index + 1} is not an object")
        _check_entry(entry, index)

        doc_id = str(entry["id"]).strip()
        if doc_id in seen:
            raise CorpusError(f"duplicate document id {doc_id!r}")
        seen.add(doc_id)

        path = (corpus_dir / str(entry["file"])).resolve()
        if corpus_dir not in path.parents:
            raise CorpusError(f"{doc_id}: the file must live under {corpus_dir}")
        if not path.is_file():
            raise CorpusError(f"{doc_id}: no such file: {path}")

        text = unicodedata.normalize("NFC", path.read_text(encoding="utf-8")).strip()
        if not text:
            raise CorpusError(f"{doc_id}: the document file is empty")

        documents.append(Document(
            id=doc_id,
            language=entry["language"],
            title=str(entry["title"]).strip(),
            publisher=str(entry["publisher"]).strip(),
            source_url=str(entry["source_url"]).strip(),
            licence=str(entry["licence"]).strip(),
            licence_url=str(entry["licence_url"]).strip(),
            retrieved_on=str(entry["retrieved_on"]).strip(),
            path=path,
            text=text,
            relative_file=str(entry["file"]).strip().replace("\\", "/"),
            notes=str(entry.get("notes", "")).strip(),
        ))

    if language is not None:
        documents = [d for d in documents if d.language == language]

    if require_full:
        for lang in ("fr", "en"):
            count = sum(1 for d in documents if d.language == lang)
            if count < REQUIRED_PER_LANGUAGE:
                raise CorpusError(
                    f"the assignment asks for {REQUIRED_PER_LANGUAGE} {lang} "
                    f"documents; the manifest lists {count}"
                )

    return documents
