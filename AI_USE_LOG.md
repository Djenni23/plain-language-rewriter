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
  `claude-opus-5` for this session. The model identifier recorded for the 2026-12-20/21 sessions
  still has to be verified against the Claude Code session history.

