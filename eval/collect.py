"""Collect the evaluation corpus from the two public sources.

    python -m eval.collect              # fetch what is missing
    python -m eval.collect --refresh    # fetch everything again
    python -m eval.collect --list       # show what the corpus holds

The documents come from two public administrations whose material may be
reused and cited:

* **service-public.fr** (Direction de l'information legale et administrative).
  Its "Mise a disposition des donnees" page states that the content is
  published under the Licence Ouverte / Open Licence and is freely reusable.
* **GOV.UK** (Government Digital Service). Its pages carry the Open
  Government Licence v3.0 unless a page says otherwise.

The pages to collect are listed in ``eval/sources.json``. Nothing here chooses
documents on its own: a page enters the corpus only when its URL, publisher
and licence are written in that file by hand.

Why a script rather than copy and paste: the report has to be reproducible.
Anyone can re-run this and obtain the same text files, and the extraction
rules are visible instead of being a sequence of mouse selections nobody can
check. The rules are deliberately narrow, one per site, so that a change in a
site's markup fails loudly rather than quietly collecting a navigation menu.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from .corpus import CORPUS_DIR, DEFAULT_MANIFEST

__all__ = ["SiteRule", "SITE_RULES", "extract_text", "fetch", "collect", "main"]

EVAL_DIR = Path(__file__).resolve().parent
SOURCES_FILE = EVAL_DIR / "sources.json"

# A plain, generic client name. It says what the request is for and carries no
# personal detail.
USER_AGENT = "plain-language-rewriter/1.0 (academic coursework; corpus collection)"
REQUEST_PAUSE_SECONDS = 1.5
MIN_WORDS = 120

# Some pages run to several thousand words. Rewriting one of those would cost
# more than the rest of the corpus together and would say nothing new, since
# the system works section by section. A capped document is still a real
# public document, and the cap is recorded in the manifest for every document
# it applied to, so the report can state it.
DEFAULT_MAX_WORDS = 900

_SKIP_TAGS = {
    "script", "style", "noscript", "nav", "aside", "form", "button", "svg",
    "select", "option", "template", "iframe", "footer", "header",
}
_BLOCK_TAGS = {
    "p", "li", "div", "section", "article", "br", "tr", "td", "th",
    "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "blockquote",
}
# Elements that never carry an end tag. Counting them would unbalance the
# depth tracking and make the parser lose the part of the page it is keeping.
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}


@dataclass(frozen=True)
class SiteRule:
    """Where the text of a page lives on one site, and what to leave out."""

    keep_classes: tuple[str, ...]
    drop_classes: tuple[str, ...] = ()
    drop_lines: tuple[str, ...] = ()
    # Regular expressions for markup that survives as text, such as the
    # placeholder a site writes where a tooltip is attached. Left in, these
    # words would be counted as real words and would move every readability
    # score in the results table.
    drop_patterns: tuple[str, ...] = ()


SITE_RULES: dict[str, SiteRule] = {
    "www.gov.uk": SiteRule(
        keep_classes=("gem-c-govspeak",),
        drop_classes=(
            "gem-c-contextual-sidebar", "gem-c-feedback", "govuk-accordion__section-header",
            "gem-c-cookie-banner", "gem-c-share-links", "gem-c-related-navigation",
        ),
        drop_lines=(
            "Is this page useful?", "Maybe", "Yes this page is useful",
            "No this page is not useful", "Report a problem with this page",
            "Thank you for your feedback",
        ),
    ),
    "www.service-public.fr": SiteRule(
        keep_classes=("sp-intro-content", "sp-chapter-content", "fiche-item-content"),
        drop_classes=(
            "sp-link", "sp-geo", "sp-autocomplete", "sp-notation", "sp-bloc-autocomplete",
            "sp-modal", "sp-input-wrap", "sp-checkbox", "choice-tree", "fr-footer",
            "sp-share", "sp-breadcrumb", "sp-feedback",
        ),
        drop_lines=(
            "Verifie le", "Cette page vous a-t-elle ete utile ?",
            "Vous avez note cette page", "Signaler un probleme",
            "Besoin d'aide ?", "Une remarque ?", "Services en ligne et formulaires",
            "Questions ? Reponses !", "Et aussi", "Pour en savoir plus",
            "Voir aussi", "Textes de loi et references",
        ),
        # "sans domicile stable: titleContent" -> "sans domicile stable"
        drop_patterns=(r"\s*:?\s*titleContent\w*",),
    ),
}


class _TextExtractor(HTMLParser):
    """Collect the readable text of the parts of a page a rule keeps."""

    def __init__(self, rule: SiteRule) -> None:
        super().__init__(convert_charrefs=True)
        self.rule = rule
        self._depth = 0
        self._keep_depth: int | None = None
        self._skip_depth: int | None = None
        self._parts: list[str] = []
        self.title: str | None = None
        self._in_title = False

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _classes(attrs: list[tuple[str, str | None]]) -> str:
        for name, value in attrs:
            if name == "class" and value:
                return value
        return ""

    def _keeping(self) -> bool:
        return self._keep_depth is not None and self._skip_depth is None

    # -- parser ---------------------------------------------------------
    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _VOID_TAGS:
            if self._keeping() and tag in _BLOCK_TAGS:
                self._parts.append("\n")
            return

        self._depth += 1

        if tag == "title" and self.title is None:
            self._in_title = True
            return

        if self._skip_depth is not None:
            return

        classes = self._classes(attrs)

        if tag in _SKIP_TAGS or any(bad in classes for bad in self.rule.drop_classes):
            if self._keeping() or self._keep_depth is None:
                self._skip_depth = self._depth
            return

        if self._keep_depth is None and any(good in classes for good in self.rule.keep_classes):
            self._keep_depth = self._depth
            return

        if self._keeping() and tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID_TAGS:
            return
        if tag == "title":
            self._in_title = False

        if self._keeping() and tag in _BLOCK_TAGS:
            self._parts.append("\n")
        if self._skip_depth == self._depth:
            self._skip_depth = None
        if self._keep_depth == self._depth:
            self._keep_depth = None

        self._depth = max(0, self._depth - 1)

    def handle_data(self, data: str) -> None:
        if self._in_title and self.title is None:
            self.title = data.strip() or None
            return
        if self._keeping() and data.strip():
            self._parts.append(data)

    @property
    def text(self) -> str:
        return "".join(self._parts)


def _tidy(text: str, rule: SiteRule) -> str:
    """Turn the collected fragments into readable paragraphs."""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    for pattern in rule.drop_patterns:
        text = re.sub(pattern, "", text)

    lines: list[str] = []
    for raw in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if not line:
            lines.append("")
            continue
        folded = _fold(line)
        if any(_fold(skip) in folded for skip in rule.drop_lines):
            continue
        if len(line) < 2:
            continue
        if lines and lines[-1] == line:        # the same label twice over
            continue
        lines.append(line)

    out: list[str] = []
    for line in lines:
        if line == "" and (not out or out[-1] == ""):
            continue
        out.append(line)
    return "\n".join(out).strip()


def _fold(text: str) -> str:
    """Compare text without accents or case, so the skip list stays readable."""
    stripped = unicodedata.normalize("NFD", text)
    return "".join(c for c in stripped if not unicodedata.combining(c)).casefold()


def extract_text(html: str, url: str) -> tuple[str, str | None]:
    """The readable text of ``html``, and the page title.

    Raises ``ValueError`` for a site with no rule, or when the rule matched
    nothing: silently returning an empty document would put a hole in the
    corpus that only shows up as a strange number later.
    """
    host = urlparse(url).netloc
    rule = SITE_RULES.get(host)
    if rule is None:
        raise ValueError(
            f"no extraction rule for {host}; add one to SITE_RULES and say in "
            "the report where the text of that site comes from"
        )

    parser = _TextExtractor(rule)
    parser.feed(html)
    text = _tidy(parser.text, rule)
    if not text:
        raise ValueError(
            f"the rule for {host} matched nothing in {url}; the markup has "
            "probably changed"
        )

    title = parser.title
    if title:
        title = re.sub(r"\s*[|-]\s*(Service Public|GOV\.UK)\s*$", "", title).strip()
    return text, title


def cap_words(text: str, max_words: int | None) -> tuple[str, bool]:
    """Keep whole paragraphs up to ``max_words``. Never cuts mid-sentence."""
    if max_words is None:
        return text, False
    if len(text.split()) <= max_words:
        return text, False

    kept: list[str] = []
    total = 0
    for paragraph in text.split("\n"):
        words = len(paragraph.split())
        if total and total + words > max_words:
            break
        kept.append(paragraph)
        total += words
    return "\n".join(kept).strip(), True


def fetch(url: str, *, timeout: int = 30) -> str:
    """Download one page as text."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "fr,en;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


# --------------------------------------------------------------------------
# Collection
# --------------------------------------------------------------------------

@dataclass
class CollectionResult:
    """What one run of the collector did."""

    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)


def _load_sources(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError(f"{path} holds no 'sources' list")
    return sources


def collect(
    sources_path: Path = SOURCES_FILE,
    manifest_path: Path = DEFAULT_MANIFEST,
    corpus_dir: Path = CORPUS_DIR,
    *,
    refresh: bool = False,
    only: str | None = None,
    pause: float = REQUEST_PAUSE_SECONDS,
    max_words: int | None = DEFAULT_MAX_WORDS,
    verbose: bool = True,
) -> CollectionResult:
    """Fetch every listed page that is not already stored, and write the manifest."""
    sources = _load_sources(sources_path)
    manifest_path = Path(manifest_path)
    corpus_dir = Path(corpus_dir)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = {entry["id"]: entry for entry in manifest.get("documents", [])}
    result = CollectionResult()
    today = date.today().isoformat()

    for source in sources:
        doc_id = source["id"]
        if only and only != doc_id:
            continue

        relative = f"{source['language']}/{doc_id}.txt"
        target = corpus_dir / relative

        if target.is_file() and not refresh:
            result.skipped.append(doc_id)
            continue

        try:
            html = fetch(source["source_url"])
            text, page_title = extract_text(html, source["source_url"])
        except (urllib.error.URLError, ValueError, TimeoutError) as exc:
            result.failed.append((doc_id, f"{type(exc).__name__}: {exc}"))
            if verbose:
                print(f"  FAILED {doc_id}: {exc}")
            continue

        text, capped = cap_words(text, source.get("max_words", max_words))
        words = len(text.split())
        if words < MIN_WORDS:
            result.failed.append((doc_id, f"only {words} words extracted"))
            if verbose:
                print(f"  FAILED {doc_id}: only {words} words extracted")
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")

        entries[doc_id] = {
            "id": doc_id,
            "language": source["language"],
            "title": source.get("title") or page_title or doc_id,
            "publisher": source["publisher"],
            "source_url": source["source_url"],
            "licence": source["licence"],
            "licence_url": source["licence_url"],
            "retrieved_on": today,
            "file": relative,
            "notes": " ".join(filter(None, [
                source.get("notes", ""),
                f"Shortened to the first {words} words of the page; the whole "
                "page is at the URL above." if capped else "",
            ])).strip(),
        }
        result.written.append(doc_id)
        if verbose:
            print(f"  wrote {relative}  ({words} words)")
        time.sleep(pause)

    order = [s["id"] for s in sources]
    manifest["documents"] = [entries[i] for i in order if i in entries]
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m eval.collect",
        description="Collect the evaluation corpus from the sources listed in eval/sources.json.",
    )
    parser.add_argument("--refresh", action="store_true",
                        help="fetch pages again even when the text file exists")
    parser.add_argument("--only", default=None, help="collect a single document id")
    parser.add_argument("--list", action="store_true",
                        help="list what the corpus holds and exit")
    parser.add_argument("--sources", type=Path, default=SOURCES_FILE)
    parser.add_argument("--max-words", type=int, default=DEFAULT_MAX_WORDS,
                        help="cap each document at this many whole paragraphs' worth "
                             "of words (0 keeps the whole page)")
    args = parser.parse_args(argv)

    if args.list:
        from .corpus import load_corpus
        documents = load_corpus()
        for document in documents:
            print(f"{document.id:<16}{document.language}  {document.words:>5} words  "
                  f"{document.title}")
        print(f"\n{len(documents)} documents "
              f"({sum(1 for d in documents if d.language == 'fr')} fr, "
              f"{sum(1 for d in documents if d.language == 'en')} en)")
        return 0

    print(f"collecting into {CORPUS_DIR}")
    result = collect(
        args.sources,
        refresh=args.refresh,
        only=args.only,
        max_words=args.max_words or None,
    )
    print(f"\nwritten: {len(result.written)}   already present: {len(result.skipped)}   "
          f"failed: {len(result.failed)}")
    for doc_id, reason in result.failed:
        print(f"  {doc_id}: {reason}")
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
