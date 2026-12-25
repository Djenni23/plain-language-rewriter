"""Shared pytest configuration.

The MCP tests talk to the server over stdio, which is asynchronous. anyio
ships a pytest plugin; this fixture tells it to run those tests on asyncio.
"""

import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"
