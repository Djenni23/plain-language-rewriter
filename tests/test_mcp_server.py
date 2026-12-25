"""End-to-end tests of the MCP server through a real MCP client.

The grading scheme requires that the project's own MCP server "works with a
standard MCP client". These tests therefore do not import the tool functions
and call them directly. They launch ``mcp_server.server`` as a subprocess over
stdio and talk to it with the client from the official ``mcp`` package, which
is what Claude Desktop, Claude Code and any other MCP client do.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

PROJECT_ROOT = Path(__file__).resolve().parents[1]

SERVER = StdioServerParameters(
    command=sys.executable,
    args=["-m", "mcp_server.server"],
    cwd=str(PROJECT_ROOT),
)


def payload(result) -> dict:
    """Return the JSON a tool call produced."""
    if getattr(result, "structuredContent", None):
        content = result.structuredContent
        # MCPServer wraps a bare return value under "result".
        return content.get("result", content)
    return json.loads(result.content[0].text)


@pytest.fixture
async def session():
    async with stdio_client(SERVER) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            yield client


# --------------------------------------------------------------------------
# R2: at least two tools, and at least one resource or prompt
# --------------------------------------------------------------------------

@pytest.mark.anyio
async def test_server_exposes_its_four_tools(session):
    names = {tool.name for tool in (await session.list_tools()).tools}
    assert names == {
        "readability_scores",
        "compare_readability",
        "split_document",
        "check_plain_language",
    }


@pytest.mark.anyio
async def test_server_exposes_both_rule_resources(session):
    uris = {str(resource.uri) for resource in (await session.list_resources()).resources}
    assert uris == {"plain-language://rules/en", "plain-language://rules/fr"}


@pytest.mark.anyio
async def test_server_exposes_the_rewrite_prompt(session):
    names = {prompt.name for prompt in (await session.list_prompts()).prompts}
    assert "rewrite_section" in names


@pytest.mark.anyio
async def test_every_tool_is_documented(session):
    """An undocumented tool is unusable by a model."""
    for tool in (await session.list_tools()).tools:
        assert tool.description and len(tool.description) > 40


# --------------------------------------------------------------------------
# The tools do what they claim
# --------------------------------------------------------------------------

@pytest.mark.anyio
async def test_readability_scores_over_the_wire(session):
    result = await session.call_tool(
        "readability_scores",
        {"text": "We refused your claim. You can appeal within 28 days.", "language": "en"},
    )
    data = payload(result)
    assert data["sentences"] == 2
    assert data["words"] == 9   # "28" is a number, not a word
    assert data["grade_level"] is not None


@pytest.mark.anyio
async def test_french_scores_have_no_grade_level(session):
    result = await session.call_tool(
        "readability_scores",
        {"text": "Nous avons refus\u00e9 votre demande.", "language": "fr"},
    )
    assert payload(result)["grade_level"] is None


@pytest.mark.anyio
async def test_compare_readability_detects_an_improvement(session):
    result = await session.call_tool(
        "compare_readability",
        {
            "original": (
                "Notwithstanding the provisions of the preceding paragraph, an "
                "applicant who has been notified of a determination adverse to "
                "their interests may submit representations in writing."
            ),
            "rewritten": "We refused your claim. You can write to us to disagree.",
            "language": "en",
        },
    )
    data = payload(result)
    assert data["easier"] is True
    assert data["delta"]["reading_ease"] > 0
    assert data["delta"]["lix"] < 0


@pytest.mark.anyio
async def test_split_document_over_the_wire(session):
    document = (
        "# Decision\n\nWe refused your claim.\n\n"
        "# How to appeal\n\nWrite to us within one month.\n"
    )
    data = payload(await session.call_tool("split_document", {"text": document}))
    assert data["count"] == 2
    assert [s["title"] for s in data["sections"]] == ["Decision", "How to appeal"]
    assert [s["id"] for s in data["sections"]] == ["s001", "s002"]


@pytest.mark.anyio
async def test_check_plain_language_over_the_wire(session):
    data = payload(await session.call_tool(
        "check_plain_language",
        {"text": "Notwithstanding the rule, it is necessary to make an application.",
         "language": "en"},
    ))
    assert data["count"] > 0
    assert {"jargon", "impersonal", "nominalisation"} <= set(data["by_rule"])


# --------------------------------------------------------------------------
# Resources and prompt
# --------------------------------------------------------------------------

@pytest.mark.anyio
async def test_english_rules_resource_can_be_read(session):
    result = await session.read_resource("plain-language://rules/en")
    text = result.contents[0].text
    assert "Rule 0" in text and "meaning first" in text


@pytest.mark.anyio
async def test_french_rules_resource_can_be_read(session):
    result = await session.read_resource("plain-language://rules/fr")
    text = result.contents[0].text
    assert "R\u00e8gle 0" in text and "le sens d'abord" in text


@pytest.mark.anyio
async def test_rewrite_prompt_carries_the_meaning_rule_first(session):
    result = await session.get_prompt(
        "rewrite_section", {"section_text": "The claim was refused.", "language": "en"}
    )
    text = result.messages[0].content.text
    assert "Do not change the meaning" in text
    assert "The claim was refused." in text
    assert text.index("Do not change the meaning") < text.index("short sentences")


# --------------------------------------------------------------------------
# Errors reach the client instead of killing the server
# --------------------------------------------------------------------------

@pytest.mark.anyio
async def test_a_bad_language_is_reported_as_an_error(session):
    result = await session.call_tool(
        "readability_scores", {"text": "Hallo Welt.", "language": "de"}
    )
    assert result.is_error


@pytest.mark.anyio
async def test_the_server_survives_a_failed_call(session):
    await session.call_tool("readability_scores", {"text": "", "language": "en"})
    data = payload(await session.call_tool(
        "readability_scores", {"text": "Still working.", "language": "en"}
    ))
    assert data["words"] == 2
