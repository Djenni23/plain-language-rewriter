---
name: plain-language
description: >
  Rewrite French or English public-service documents in plain language without
  changing their meaning, and check a rewrite against its original. Use this
  skill whenever a document from a government department, a benefits or tax
  office, a town hall, a university registry or a public utility has to be made
  easier to read, or whenever a plain-language rewrite has to be verified. It
  covers both French and English and never translates between them.
---

# Plain-language rewriting of public-service documents

## When this skill applies

A reader has received an official document and cannot act on it: a benefit
decision, a tax notice, an application form, a housing letter, a summons to
provide evidence. The document has to say the same thing in words the reader
can use.

This skill does **not** apply to:

- translating between French and English — a rewrite stays in its source
  language;
- summarising — nothing may be dropped;
- giving advice about the reader's situation — the system rewrites the
  document and nothing else.

## The one rule that outranks the others

**Do not change the meaning.** A rewrite that reads beautifully and moves one
deadline, one amount or one condition has failed, and is worse than no rewrite
at all, because a reader will act on it.

Concretely, never:

- add a fact, figure, date, condition, right or obligation that is not in the
  original;
- drop one;
- resolve an ambiguity by guessing which reading was intended — keep it
  ambiguous;
- turn "may" into "will", "can" into "must", or a recommendation into an
  obligation;
- convert, round or recompute any number;
- change a date format in a way that changes the date (French `03/04` is
  3 April, English `03/04` may be 4 March — copy the original wording).

When plain language and meaning conflict, meaning wins and the sentence stays
difficult.

## Procedure

### 1. Identify the language

Decide `fr` or `en` from the document itself, and keep it for the whole run.
A document that mixes the two is split by language, and each part is handled
in its own language.

### 2. Read the rules for that language

Read `plain-language://rules/en` or `plain-language://rules/fr` from the
MCP server. Those two resources are the authoritative rule list; this file
describes the procedure around them.

### 3. Measure the original

Call `readability_scores` on the whole document. Record the figures. They are
the "before" column of the evaluation and must never be estimated by eye.

### 4. Split

Call `split_document`. Rewrite one section at a time. Keep each section's `id`
attached to its rewrite — the fact checker needs it to compare the right pair,
and the human reviewer needs it to find the passage in the original.

### 5. Rewrite each section

Apply the rules from the resource file. Keep the section's heading structure.
Return only the rewritten passage.

### 6. Check the rewrite mechanically

Call `check_plain_language` on the rewrite, and `compare_readability` on the
pair. If `easier` is false, the rewrite did not do its job: try once more. If
it is false again, keep the better of the two and say so — do not keep
rewriting until the numbers look good, because that is how meaning gets lost.

### 7. Check the rewrite for meaning

This is a separate step performed by a separate agent with separate
instructions, never by the agent that wrote the text. An agent is a poor judge
of its own output. See `agents/fact_checker.py`.

### 8. Stop, and ask

The system never releases a rewritten document on its own. It presents the
original, the rewrite, the readability change and every finding of the fact
checker, and waits for a human to approve, reject or edit. See R6 and
`agents/pipeline.py`.

## Terms that must survive a rewrite

Keep these exactly, and explain them in a short clause at first use:

**English** — appeal, tribunal, statutory, mandatory reconsideration, named
benefits (Universal Credit, Housing Benefit), named regulations and their
numbers, case and reference numbers.

**French** — recours gracieux, recours contentieux, tribunal administratif,
named prestations (RSA, APL, prime d'activité), references to an article or a
décret and their numbers, numéro de dossier.

Replacing one of these with an everyday word changes what the reader is
entitled to do.

## French-specific traps

- **Accents carry meaning and syllables.** Never strip them. `securite` and
  `sécurité` are not the same word to the readability tools.
- **Number format.** A space separates thousands and a comma marks decimals:
  `1 250,50 €`. Do not switch to the English form.
- **Vouvoiement.** Address the reader as `vous`, never `tu`, in a public
  document.
- **"Il convient de" and "il appartient à"** are the two commonest impersonal
  forms in French administrative prose. Both become `vous devez`.

## English-specific traps

- **"Shall"** is ambiguous between obligation and future. Read the original
  carefully and write `must` only when the text truly imposes a duty.
- **Dates.** `28 days` is not `a month`, and `one month` is not `30 days`.
  Copy the original unit.
- **"May"** means permission or possibility, never obligation.

## What good looks like

Original:

> Notwithstanding the provisions of paragraph 2, an applicant who has been
> notified of a determination adverse to their interests may, within a period
> not exceeding twenty-eight days from the date of such notification, submit
> representations in writing to the determining authority.

Rewrite:

> We have refused your application. If you disagree, you can write to us. You
> must write within 28 days of the date on this letter.

What was preserved: the refusal, the right to object, the written form, the
28-day limit, the start of that period. What changed: sentence length, voice,
and who is addressed. Nothing was added, and nothing was lost.

## What a failed rewrite looks like

> You have 28 days to appeal to the tribunal.

Two meaning changes hiding in one short sentence. The original offered written
representations to the deciding authority, not an appeal, and never mentioned
a tribunal. The rewrite is easier to read and tells the reader to do the wrong
thing.

## Helper script

`scripts/report_card.py` prints a one-screen before/after summary for a pair of
files. Run it from the repository root:

```
python skills/plain-language/scripts/report_card.py original.txt rewrite.txt --lang fr
```
