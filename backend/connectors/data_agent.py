"""Service layer for querying the Fabric Data Agent."""

import typing as t

from mcp import ClientSession

from backend.connectors.auth import get_fabric_token
from backend.connectors.fabric_mcp import create_mcp_session
from backend.config import DATA_AGENT_TOOL_NAME


class DataAgentService:
    """Query the Fabric Data Agent over MCP."""

    def __init__(self) -> None:
        self._token = get_fabric_token()

    async def list_tools(self) -> list[dict[str, t.Any]]:
        """Discover the tools exposed by the Data Agent."""
        async with create_mcp_session(self._token) as session:
            result = await session.list_tools()
            return [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.inputSchema,
                }
                for tool in result.tools
            ]

    async def ask(self, question: str) -> str:
        """Send a natural-language question to the Data Agent.

        Returns the agent's text response.
        """
        async with create_mcp_session(self._token) as session:
            result = await session.call_tool(
                DATA_AGENT_TOOL_NAME,
                {"userQuestion": question},
            )
            parts: list[str] = []
            for block in result.content:
                if hasattr(block, "text"):
                    parts.append(block.text)
            return "\n".join(parts)
