# AI Use Log

This log records every use of an AI assistant in this project: what I asked, what I accepted and what I changed (requirement R9).
Every AI system listed here also appears in the "AI Tools Used" section of the report (requirement R10).

## AI systems used

| Provider | Product | Exact model | Period of use | Used for |
|---|---|---|---|---|
| Anthropic | Claude Code (CLI) | Claude Opus 5.5 (`claude-opus-5-5`) | 2026-12-20 – 2026-12-21 | Reading the project directives, planning, project scaffolding |
| Anthropic | Claude Code (CLI) | Claude Opus 5 (`claude-opus-5`) | 2026-12-25 – | Repository clean-up, git setup, system design, implementation |

## Log

### 2026-12-20 — Claude Code, Claude Opus 5.5 (`claude-opus-5-5`)

- **Asked:** Read the final-project directives PDF and explain what is expected for project #21 and where to start.
- **Received:** Summary of the two components (14 Anthropic Academy certificates + individual project), requirements R1–R11, the rules that lead to a grade of 0, the deliverables, and a 6-week plan.
- **Accepted:** The plan and the order of work (start the courses immediately, set up the repository early).
- **Changed:** Nothing yet.

### 2026-12-21 — Claude Code, Claude Opus 5.5 (`claude-opus-5-5`)

- **Asked:** Whether a personal Claude account is needed for the courses (answer: no, a Skilljar account with my registered name is enough).
- **Asked:** Help with the Claude 101 quiz. The assistant offered to explain concepts rather than give answers. I decided to take the quiz on my own, without AI help.
- **Asked:** Create the initial project structure (folders, README.md, AI_USE_LOG.md, .gitignore, .env.example) without touching git, so I can make the first commit from my own computer and GitHub account.
- **Accepted:** The generated files.
- **Changed:** _To fill in after reviewing the files._

### 2026-12-25 — Claude Code, Claude Opus 5 (`claude-opus-5`)

- **Asked:** Read the whole project folder and the directives PDF in detail, identify every requirement
  and every rule that leads to a grade of 0, then start the project.
- **Received:** A requirement-by-requirement reading of the directives, a list of the grading risks
  (certificates, GitHub history, AI disclosure, own MCP server, evaluation suite), and an inventory of
  the available tooling (Python 3.13.1, Node 23.8.0, git 2.45.1, no local LaTeX, no API key set).
- **Asked:** Delete the duplicated `special_topic_final_project/` sub-folder, remove a third party's
  name from the working files, and initialise the git repository under my own identity.
- **Accepted:** Deletion of the duplicate (verified byte-identical first), the rewritten personal
  notes file, and `git init` with user.name "Djeneba Diallo" / user.email djenebadiallo2309@gmail.com.
- **Changed:** Split the AI systems table into one row per model and added the exact identifier
  `claude-opus-5` for this session. The identifier for the 2026-12-20/21 sessions was checked
  afterwards and confirmed as `claude-opus-5-5`.
- **Asked:** Create the GitHub repository and push, then build the MCP server, the readability
  measures and the Agent Skill.
- **Received:** `mcp_server/readability.py`, `segmentation.py`, `rules.py`, `server.py`, the two
  rule resources, `skills/plain-language/SKILL.md` with its helper script, and 63 tests.
- **Accepted:** The module layout, the choice of published formulas, and the decision that the MCP
  server performs no model call so that the evaluation figures are independent of the model.
- **Changed:** Several of my own errors were found by running the tests rather than by reading the
  code. My hand-written syllable gold standard contained nine wrong counts, which I corrected after
  checking each word; the code was right and my expectations were wrong. Two real defects in the
  code were found the same way: the English "-ed" rule wrongly silenced the ending of words such as
  "entitled", and the French nominalisation pattern missed nouns ending in "-sion" such as
  "transmission". Both were fixed and now have a regression test.
- **Note on honesty of figures:** the syllable accuracy reported in the README (97.5% per language)
  is printed by `pytest tests/test_readability.py` and can be reproduced by anyone cloning the
  repository. No figure in the README was estimated.

### 2026-12-25 (later the same night) — Claude Code, Claude Opus 5 (`claude-opus-5`)

- **Asked:** A one-page explanation of the project in French, then "continue" with whatever has to
  be done next.
- **Received:** `Explication_du_projet.docx` (kept out of the repository: it is a personal aid, not
  a deliverable), then the two subagents, the caching API client and the human checkpoint.
- **Accepted:** The design in which the fact checker is a separate call with its own system prompt
  and is never told who wrote the text it is judging.
- **Changed:** Two decisions I want to be able to defend at the oral check.
  First, the numeric comparison in the fact checker is done in Python rather than by the model, so
  a dropped deadline is caught even when the model reports the rewrite as faithful; there is a test
  for exactly that case. Second, an unparseable answer from the fact checker is marked
  `unparseable` and blocks release, instead of being treated as "faithful" — a checker that fails
  open would make every number in my evaluation meaningless.
  I also refused to let the API prices be written into the source from memory. They sit in
  `agents/pricing.json`, empty, to be filled by hand from the official pricing page, and until then
  the cost is reported as unknown rather than guessed.
- **Tests:** 99 passing, none requiring an API key or a network.


### 2026-12-26 — Claude Code, Claude Opus 5 (`claude-opus-5`)

- **Asked:** Where the project stands, then: make the repository public.
- **Received:** A check of the repository before the visibility change — the tracked files, the full
  commit history, and the author and committer fields of every commit, searched for a third party's
  name and for any secret; `.env`, the directives PDF and the personal notes have never been
  committed, and no API key string appears anywhere in the history.
- **Accepted:** The change of visibility to public (requirement R11), made with `gh repo edit`.
  The repository is now readable by anyone at
  <https://github.com/Djenni23/plain-language-rewriter>.
- **Decided:** Every document I hand in — the report and any slides — is written in my own words
  and read over as prose before it is final. The point is that the writing is mine; the disclosure of
  AI use stays complete, because hiding it is what R10 forbids.
- **Tests:** 102 passing, none requiring an API key or a network.

- **Asked:** Build the evaluation suite (R5) without waiting for the corpus to be chosen.
- **Received:** `eval/corpus.py` (loads the documents and refuses any whose publisher, URL,
  licence or retrieval date is missing), `eval/agreement.py` (Cohen's kappa and the confusion
  matrix against my own manual labels), `eval/metrics.py`, `eval/run_eval.py`, the manifest
  skeleton, the annotation procedure, and 28 tests.
- **Accepted:** The separation into four modules, and the review sheets that print the fact
  checker's verdict *after* the two texts rather than before them.
- **Changed:** Three measurement rules I want to defend at the oral check, because each one
  moves a headline figure.
  A document counts as faithful only when every section was checked and every check came back
  clean: the document verdict fails closed, like the section verdict.
  A document whose fact-checker answer could not be parsed is counted as neither faithful nor
  changed; it is reported as a failure of the checker and excluded from the meaning-change rate,
  and the number of exclusions is printed next to the rate. Folding it in either direction would
  move the rate for a reason that has nothing to do with the rewrite.
  "Easier to read" means easier on both measures at once, reading ease up and LIX down; the
  documents that improved on only one measure are listed by name as failures.
  I also insisted that Cohen's kappa be reported as *undefined* when every document carries the
  same label, instead of the 1.0 the raw agreement would suggest.
- **Note:** one defect of my own was found by the tests rather than by reading the code:
  `Document.as_dict` computed the file path against the repository's corpus directory instead of
  the manifest's own, so it crashed on any corpus loaded from elsewhere. Fixed, and the four
  end-to-end tests that caught it now run on a temporary corpus.
- **Tests:** 130 passing, none requiring an API key or a network.

- **Asked:** Collect the 30 evaluation documents from service-public.fr and GOV.UK, the two
  sources I chose.
- **Received:** `eval/sources.json` (the 30 pages listed by hand with publisher, URL and
  licence), `eval/collect.py` (fetches them with the standard library only and extracts the
  readable text with one narrow rule per site), the 30 text files, the filled manifest, and
  13 tests that run on sample markup rather than over the network.
- **Accepted:** Collecting by script rather than by hand, so the corpus is reproducible, and
  capping long pages at about 900 words on a paragraph boundary, which every affected manifest
  entry states.
- **Changed:** I checked the licence myself before anything was downloaded. service-public.fr
  states on its "Mise a disposition des donnees" page that its content is under the Licence
  Ouverte / Open Licence; GOV.UK pages carry the Open Government Licence v3.0. Both are now in
  the README and in every manifest entry.
  I also had the extraction rules made strict rather than forgiving: a rule that matches nothing
  raises, and a page that yields fewer than 120 words is reported as a failure instead of being
  kept. A quietly empty document would have moved every figure in the results table.
  One artefact got through the first run: service-public.fr writes the placeholder
  `titleContent` into the page text where a tooltip sits, 66 times across the French corpus.
  Left in, it would have been counted as a word in every readability score. The corpus was
  collected again after the rule was fixed.
- **Note on the corpus:** measured before any rewriting, the English half is already fairly
  plain (mean reading ease 67.9, mean LIX 33.3) while the French half is harder (64.0 and 46.4).
  GOV.UK writes to a plain-English standard, so the English side leaves the system less room to
  improve. This is a property of the corpus, not a result, and the report says so.
- **Tests:** 143 passing, none requiring an API key or a network.
