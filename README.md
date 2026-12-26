# Bilingual (French–English) Plain-Language Rewriting Assistant for Public-Service Documents

Final project, Special Topics in Artificial Intelligence (M.Sc. Artificial
Intelligence and Intelligent Systems).

**Author:** Djeneba Diallo (ID 262168023)
**Repository:** <https://github.com/Djenni23/plain-language-rewriter>

## Problem

Official public-service documents are hard to read, and simplifying them can
change what they say. A rewrite that reads well but moves a deadline, an
amount or a condition is worse than no rewrite at all, because the reader will
act on it.

This system rewrites French and English public-service documents in plain
language, measures whether the result is genuinely easier, checks whether the
meaning survived, and refuses to release anything until a human approves it.

## Architecture

```
                   ┌──────────────────────────────┐
   document ──────▶│  pipeline  (agents/)         │
                   └───────────┬──────────────────┘
                               │
        ┌──────────────────────┼───────────────────────┐
        │                      │                       │
        ▼                      ▼                       ▼
  ┌───────────┐        ┌───────────────┐       ┌────────────────┐
  │ MCP server│        │  rewriter     │       │  fact checker  │
  │ (own, R2) │◀──────▶│  subagent     │       │  subagent      │
  │           │        │  Claude API   │       │  Claude API    │
  │ 4 tools   │        └───────────────┘       └────────┬───────┘
  │ 2 resources                                         │
  │ 1 prompt  │                                         │
  └───────────┘                                         ▼
   deterministic                              ┌────────────────────┐
   Python only                                │ HUMAN CHECKPOINT   │
   no model calls                             │ approve / reject   │
                                              └────────────────────┘
                                                        │
                                                   released
```

The separation matters: **the MCP server never calls a language model.** Every
readability figure and every rule finding is computed in deterministic Python.
If the model produced its own measurements, a claim such as "reading ease
improved by 46 points" would be the model marking its own homework.

| Component | Role | Folder | Status |
|---|---|---|---|
| MCP server | Readability, rule checks, document splitting | `mcp_server/` | done |
| Agent Skill | Plain-language rules and procedure (`SKILL.md`) | `skills/plain-language/` | done |
| Subagent: rewriter | Rewrites each section | `agents/rewriter.py` | done |
| Subagent: fact checker | Compares rewrite with original, flags meaning changes | `agents/fact_checker.py` | done |
| Human checkpoint | Nothing is released without explicit approval | `agents/pipeline.py` | done |
| Evaluation | 30 documents (15 FR, 15 EN), automated metrics | `eval/` | in progress |
| Report | IEEE two-column LaTeX | `report/` | in progress |

## Install and run (under 15 minutes)

Requires Python 3.11 or newer. Tested on Python 3.13.1, Windows 11.

```bash
git clone https://github.com/Djenni23/plain-language-rewriter.git
cd plain-language-rewriter

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Run the test suite — it needs no API key and no network:

```bash
pytest
```

Try the MCP server's measurements on a pair of files:

```bash
python skills/plain-language/scripts/report_card.py \
    path/to/original.txt path/to/rewrite.txt --lang fr
```

### Run the system on a document

```bash
# no API key needed: echoes each passage back, to show the pipeline
python -m agents.run data/sample/en_housing_decision.txt --lang en --offline

# the real thing, once .env holds a key
python -m agents.run path/to/letter.txt --lang fr
```

The run prints the readability change, every fact-checker finding with its
severity, the token count and the cost, and then **stops**. Nothing is
released until a person types their name at the prompt, and a document the
fact checker blocked additionally needs the word `override`.

### The MCP server

Start it over stdio:

```bash
python -m mcp_server.server
```

To use it from Claude Desktop or Claude Code, add this to the MCP client
configuration, replacing the path:

```json
{
  "mcpServers": {
    "plain-language": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "mcp_server.server"],
      "cwd": "/absolute/path/to/plain-language-rewriter"
    }
  }
}
```

It exposes:

| Kind | Name | Purpose |
|---|---|---|
| tool | `readability_scores` | Measure one text |
| tool | `compare_readability` | Measure an original against its rewrite |
| tool | `split_document` | Cut a document into rewritable sections |
| tool | `check_plain_language` | List plain-language rule violations |
| resource | `plain-language://rules/en` | The English rule set |
| resource | `plain-language://rules/fr` | The French rule set |
| prompt | `rewrite_section` | The rewriter subagent's instruction |

### API key

The rewriter and fact checker call the Claude API, so they need a key. The
measurement tools, the rule checks and the whole test suite do not.

```bash
cp .env.example .env
# then put your own key in .env — never commit this file
```

`.env` is in `.gitignore`. No key is stored in this repository.

## Readability measures

| Measure | Language | Source |
|---|---|---|
| Flesch Reading Ease | English | Flesch (1948) |
| Flesch–Kincaid Grade Level | English | Kincaid et al. (1975) |
| Gunning Fog Index | English | Gunning (1952) |
| Kandel–Moles Reading Ease | French | Kandel & Moles (1958) |
| LIX | both | Björnsson (1968) |

LIX is the only one of the five that is defined identically in both languages,
so it is the only score compared across French and English.

Syllable counting is heuristic, not lexicon-based. Measured against a
hand-checked gold standard of 40 words per language, it is **97.5% accurate in
both**. In both languages the single remaining error is the same phenomenon, a
vowel hiatus read as one vowel group: *pe-ri-od*, *em-plo-yeur*.

## The human checkpoint (R6)

The agents may read a document, split it, measure it, rewrite it, check a
rewrite and write a proposal to `out/pending/`. They may **not** release a
document.

`Pipeline.release()` refuses unless it is handed an `Approval` naming the
person who took the decision. It also refuses an approval issued for a
different document, a rejection, and any document the fact checker blocked
unless the reviewer passes `override_block=True`. There is no flag and no
environment variable that bypasses this. The check is Python, not a sentence
in a prompt, because a rule a model is merely asked to follow is not a
control.

A document is blocked when the fact checker reported a high-severity issue,
when its answer could not be parsed, or when a section failed to be rewritten.
A failed section keeps its original text; a passage is never silently dropped.

## Evaluation (R5)

The evaluation runs the whole system over 30 public documents, 15 French and
15 English, and reports four things: readability before and after, the rate of
meaning changes the fact checker reports, the agreement between the fact
checker and my own reading of the same documents, and the failures.

### The corpus

The 30 documents are real pages from two public administrations, collected by
a script rather than by hand so that anyone can obtain the same files:

```bash
python -m eval.collect          # fetch what is missing
python -m eval.collect --list   # show what the corpus holds
```

| Language | Source | Licence |
|---|---|---|
| French (15) | service-public.fr, Direction de l'information légale et administrative | Licence Ouverte / Open Licence 2.0 (Etalab) |
| English (15) | GOV.UK, Government Digital Service | Open Government Licence v3.0 |

`eval/sources.json` lists every page by hand, with its publisher, URL and
licence; the collector fetches nothing that is not in that file. The
extraction rules are one per site and narrow on purpose: a rule that matches
nothing raises instead of writing an empty document, and a page that yields
fewer than 120 words is reported as a failure rather than kept. Long pages are
cut at a paragraph boundary at about 900 words, and every document that was
cut says so in its manifest entry.

```bash
# the full corpus (needs ANTHROPIC_API_KEY; answers are cached on disk)
python -m eval.run_eval

# a quick check on two documents
python -m eval.run_eval --limit 2

# one language
python -m eval.run_eval --language fr
```

Every document in `eval/corpus/` is listed in `eval/corpus/manifest.json` with
its publisher, URL, licence and the date it was retrieved. The loader refuses
to run on a document that is missing any of those: a document that cannot be
cited must not appear in the results table of the report.

The command writes everything to `eval/results/`:

| File | What it holds |
|---|---|
| `results.json` | every figure the report quotes, and one record per document |
| `summary.txt` | the same figures as text |
| `documents/<id>.json` | the full proposal for one document, section by section |
| `review/<id>.md` | the original and the rewrite side by side, for the manual check |

**The manual check is not automated, on purpose.** The agreement figure is
only worth something if a person read the documents, so the review sheets
print the fact checker's verdict at the bottom, after the two texts. The
labels go in `eval/annotations/manual_review.csv`; `python -m eval.run_eval
--annotation-template` writes the empty sheet. See
[`eval/annotations/README.md`](eval/annotations/README.md).

Three measurement decisions worth knowing about:

- A document is counted as faithful only when every section was checked and
  every check came back clean. The verdict fails closed.
- A document whose fact-checker answer could not be parsed is counted as
  neither faithful nor changed. It is reported as a failure of the checker and
  excluded from the meaning-change rate, with the number of exclusions printed
  next to the rate.
- "Easier to read" means easier on both measures at once, reading ease up and
  LIX down. Documents that improved on only one are listed as failures.

Cohen's kappa is reported next to the raw agreement, because two judges who
never look at each other still agree most of the time when most documents fall
in the same class. When every document carries the same label, kappa is
undefined and the summary says so rather than printing 1.0.

## Cost reporting

`agents/pricing.json` holds the per-million-token prices and ships empty. Fill
it by hand from <https://www.anthropic.com/pricing> and record the date. Until
a price is present, the system reports token counts and reports the cost as
unknown. No price is hard-coded in the source, so no stale figure can reach
the report.

## Datasets, APIs, libraries and external sources (R10)

| Name | Type | URL | Used for |
|---|---|---|---|
| Anthropic Claude API | API | <https://docs.anthropic.com> | Rewriter and fact-checker calls |
| `anthropic` (2.25.0) | Python library | <https://github.com/anthropics/anthropic-sdk-python> | Claude API client |
| `mcp` (2.4.1) | Python library | <https://github.com/modelcontextprotocol/python-sdk> | MCP server and test client |
| `pydantic` (2.14.4) | Python library | <https://github.com/pydantic/pydantic> | Schema validation, via `mcp` |
| `anyio` (4.16.0) | Python library | <https://github.com/agronholm/anyio> | Async test support |
| `python-dotenv` (1.2.4) | Python library | <https://github.com/theskumar/python-dotenv> | Loads `.env` |
| `pytest` (9.2.0) | Python library | <https://github.com/pytest-dev/pytest> | Test suite |
| GDS content style guide | Style guidance | <https://www.gov.uk/guidance/style-guide> | English plain-language rules |
| plainlanguage.gov guidelines | Style guidance | <https://www.plainlanguage.gov/guidelines/> | English plain-language rules |
| DGLFLF plain-language guidance | Style guidance | <https://www.culture.gouv.fr/Thematiques/Langue-francaise-et-langues-de-France> | French plain-language rules |

| service-public.fr | Evaluation corpus (15 French documents) | <https://www.service-public.fr> | Public-service documents to rewrite |
| GOV.UK | Evaluation corpus (15 English documents) | <https://www.gov.uk> | Public-service documents to rewrite |

The French documents are reused under the Licence Ouverte / Open Licence 2.0
(<https://www.etalab.gouv.fr/licence-ouverte-open-licence/>), which
service-public.fr applies to its content. The English documents are reused
under the Open Government Licence v3.0
(<https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/>),
which GOV.UK applies to its pages. Each document's own entry in
`eval/corpus/manifest.json` carries its URL, licence and the date it was
retrieved.

No external source code was copied into this repository.

## AI disclosure (R9, R10)

Every use of an AI assistant in this project is recorded in
[`AI_USE_LOG.md`](AI_USE_LOG.md), with the provider, product, exact model
identifier and period of use. The report's *AI Tools Used* section lists the
same systems, and commits that an AI assistant helped produce carry a
`Co-Authored-By` line.

## Repository layout

```
mcp_server/          the project's own MCP server
  readability.py     Flesch, Flesch-Kincaid, Gunning Fog, Kandel-Moles, LIX
  segmentation.py    splits a document into rewritable sections
  rules.py           deterministic plain-language rule checks
  server.py          MCP entry point (stdio)
  resources/         the two rule sets served as MCP resources
skills/plain-language/
  SKILL.md           the Agent Skill
  scripts/           helper scripts the skill refers to
agents/
  client.py          Claude API client, disk cache, token and cost accounting
  rewriter.py        rewriter subagent
  fact_checker.py    fact-checker subagent (Python figure check + model check)
  pipeline.py        orchestration and the human checkpoint
eval/
  sources.json       the pages to collect, listed by hand with their licences
  collect.py         fetches them and writes the corpus and the manifest
  corpus/            the 30 public documents, and manifest.json with their sources
  corpus.py          loads the corpus; refuses a document that cannot be cited
  agreement.py       Cohen's kappa against my own manual reading
  metrics.py         readability, meaning-change rate, failures
  run_eval.py        the command that runs the whole evaluation
  annotations/       the manual labels, written by hand
  results/           results.json, summary.txt and the review sheets
data/                evaluation corpus
report/              IEEE LaTeX source
tests/               test suite
```

## Licence

Coursework. The plain-language guidance cited above belongs to its respective
publishers.
