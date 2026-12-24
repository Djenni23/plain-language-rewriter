# Bilingual (French–English) Plain-Language Rewriting Assistant for Public-Service Documents

Final project, Special Topics in Artificial Intelligence (M.Sc. AI and Intelligent Systems).
Author: Djeneba Diallo

## Problem

Official public-service documents are hard to read, and simplifying them can change their meaning.
This system rewrites French and English documents in plain language and checks that the meaning is preserved.

## Planned architecture

| Component | Role | Folder |
|---|---|---|
| MCP server | Tools to compute readability measures and to split documents into sections | `mcp_server/` |
| Agent Skill | Plain-language rules (`SKILL.md`) | `skills/plain-language/` |
| Subagent: rewriter | Rewrites each section in plain language | `agents/` |
| Subagent: fact checker | Compares the rewritten text with the original and flags meaning changes | `agents/` |
| Human checkpoint | A rewritten document is released only after explicit approval | `agents/` |
| Evaluation | 30 public documents (15 FR, 15 EN), automated metrics | `eval/` |
| Report | IEEE two-column LaTeX report | `report/` |

## Status

Work in progress. Installation and usage instructions will be added as the system is built.

## Installation

_To be written._ Goal: a third party can install and run the system and the evaluation in under 15 minutes.

1. Copy `.env.example` to `.env` and set your own `ANTHROPIC_API_KEY`. Never commit `.env`.

## Datasets, APIs, libraries and external sources

_Every dataset, API, library and external source code used will be listed here (requirement R10)._

| Name | Type | URL | Used for |
|---|---|---|---|
| Anthropic Claude API | API | https://docs.anthropic.com | Rewriter and fact-checker calls |
