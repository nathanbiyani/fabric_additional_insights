"""MCP connection to the Fabric Data Agent."""

import typing as t
from contextlib import asynccontextmanager

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from backend.config import FABRIC_MCP_URL


@asynccontextmanager
async def create_mcp_session(
    token: str,
) -> t.AsyncGenerator[ClientSession, None]:
    """Yield an initialised MCP session to the Fabric Data Agent."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }

    async with streamablehttp_client(
        url=FABRIC_MCP_URL,
        headers=headers,
    ) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            yield session
