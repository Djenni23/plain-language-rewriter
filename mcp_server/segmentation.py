"""Split a public-service document into sections that can be rewritten one by one.

Why the system does not rewrite a whole document in a single call:

* A long call makes the rewriter drop or merge paragraphs, and a dropped
  paragraph is exactly the kind of meaning change this project has to detect.
* The fact checker compares an original passage with its rewritten version. The
  comparison is only meaningful if the two can be aligned, so each rewritten
  passage has to keep the identifier of the passage it came from.

Each section therefore carries a stable identifier and its character offsets in
the source document. Identifiers are assigned in reading order and never reused,
so ``s003`` always denotes the same passage of the same document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict

__all__ = ["Section", "split_into_sections", "is_heading"]


# A heading written in Markdown: "# Title", "## Title".
_MD_HEADING = re.compile(r"^(#{1,6})\s+(?P<title>\S.*?)\s*$")

# A numbered administrative heading: "1.", "1.2", "3.4.5", "IV.", followed by a
# title. Both the French and the English corpora use this form.
_NUMBERED = re.compile(
    r"^(?P<label>(?:\d+(?:\.\d+)*\.?)|(?:[IVXLC]+\.))\s+(?P<title>\S.*?)\s*$"
)

# "Article 3", "Article L. 121-1", "Section 4", "Chapitre II", "Part 2".
_NAMED = re.compile(
    r"^(?P<title>(?:article|section|chapitre|chapter|part|partie|annexe|annex|"
    r"titre|title)\s+[\w.\u00b0-]+.*?)\s*$",
    re.IGNORECASE,
)


def is_heading(line: str) -> tuple[bool, str | None]:
    """Decide whether ``line`` is a heading, and return its title if it is.

    Four shapes count as a heading:

    1. a Markdown heading;
    2. a numbered heading such as "2.1 Conditions";
    3. a heading named after a structural unit, such as "Article 7";
    4. a short line in capital letters, which is how many scanned
       administrative documents mark a heading.

    A line that ends in a full stop is never a heading: in these documents that
    is a sentence, not a title.
    """
    stripped = line.strip()
    if not stripped or len(stripped) > 120:
        return False, None

    match = _MD_HEADING.match(stripped)
    if match:
        return True, match.group("title")

    if stripped.endswith((".", "!", "?", ":", ";", ",")):
        # "Article 3." alone on its line is still a heading; a longer sentence
        # that merely starts with "Article" is not.
        if not (_NAMED.match(stripped) and len(stripped.split()) <= 6):
            return False, None

    match = _NUMBERED.match(stripped)
    if match:
        return True, stripped

    match = _NAMED.match(stripped)
    if match and len(stripped.split()) <= 12:
        return True, stripped

    letters = [c for c in stripped if c.isalpha()]
    if letters and len(stripped.split()) <= 12:
        if all(c.isupper() for c in letters):
            return True, stripped

    return False, None


@dataclass(frozen=True)
class Section:
    """One passage of a document, ready to be rewritten on its own."""

    id: str
    title: str | None
    text: str
    start: int   # character offset of the passage in the source document
    end: int
    words: int
    part: int    # 1 unless a long section had to be cut; then 1, 2, 3, ...
    of_parts: int

    def as_dict(self) -> dict:
        return asdict(self)


def _count_words(text: str) -> int:
    return len(re.findall(r"[^\W\d_]+", text, re.UNICODE))


def _split_long_block(text: str, start: int, max_words: int) -> list[tuple[str, int, int]]:
    """Cut an over-long passage at paragraph boundaries.

    The cut never falls inside a paragraph: a paragraph that is itself longer
    than ``max_words`` is kept whole and returned over budget, because cutting
    mid-paragraph would hand the rewriter half a sentence.
    """
    paragraphs = [p for p in re.split(r"\n\s*\n", text)]
    chunks: list[tuple[str, int, int]] = []
    buffer: list[str] = []
    buffer_words = 0
    cursor = start
    buffer_start = start

    for index, paragraph in enumerate(paragraphs):
        # Recover the exact offset of this paragraph in the source.
        offset = text.find(paragraph, cursor - start)
        absolute = start + (offset if offset >= 0 else 0)
        words = _count_words(paragraph)

        if buffer and buffer_words + words > max_words:
            joined = "\n\n".join(buffer)
            chunks.append((joined, buffer_start, buffer_start + len(joined)))
            buffer, buffer_words = [], 0
            buffer_start = absolute

        if not buffer:
            buffer_start = absolute
        buffer.append(paragraph)
        buffer_words += words
        cursor = absolute + len(paragraph)

    if buffer:
        joined = "\n\n".join(buffer)
        chunks.append((joined, buffer_start, buffer_start + len(joined)))

    return [c for c in chunks if c[0].strip()]


def split_into_sections(text: str, max_words: int = 350) -> list[Section]:
    """Split ``text`` into sections of at most ``max_words`` words.

    A section runs from one heading to the next. Text that appears before the
    first heading becomes a section of its own, because the opening paragraph
    of an administrative letter usually carries the decision itself.

    ``max_words`` is a budget, not a guarantee: see ``_split_long_block``.
    """
    if max_words < 1:
        raise ValueError("max_words must be at least 1")

    lines = text.split("\n")
    offsets: list[int] = []
    cursor = 0
    for line in lines:
        offsets.append(cursor)
        cursor += len(line) + 1

    # Group the lines into (title, first line index, last line index) blocks.
    blocks: list[tuple[str | None, int, int]] = []
    current_title: str | None = None
    current_start = 0
    for index, line in enumerate(lines):
        heading, title = is_heading(line)
        if heading:
            if index > current_start or blocks or current_title is not None:
                blocks.append((current_title, current_start, index - 1))
            current_title = title
            current_start = index + 1
    blocks.append((current_title, current_start, len(lines) - 1))

    sections: list[Section] = []
    counter = 0
    for title, first, last in blocks:
        if first > last:
            body = ""
            start = offsets[first] if first < len(offsets) else len(text)
        else:
            start = offsets[first]
            end = offsets[last] + len(lines[last])
            body = text[start:end]
        if not body.strip() and not title:
            continue

        pieces = _split_long_block(body, start, max_words) or [(body, start, start + len(body))]
        total = len(pieces)
        for part, (chunk, chunk_start, chunk_end) in enumerate(pieces, start=1):
            counter += 1
            sections.append(
                Section(
                    id=f"s{counter:03d}",
                    title=title,
                    text=chunk.strip(),
                    start=chunk_start,
                    end=chunk_end,
                    words=_count_words(chunk),
                    part=part,
                    of_parts=total,
                )
            )

    return sections
