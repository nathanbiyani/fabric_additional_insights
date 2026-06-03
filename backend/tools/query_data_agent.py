"""Tool 1: Query the Fabric Data Agent for a direct data answer."""

import asyncio
import json

from backend.connectors.data_agent import DataAgentService

SCHEMA = {
    "type": "function",
    "function": {
        "name": "query_data_agent",
        "description": (
            "Answer a business question about AdventureWorks sales data. "
            "Sends the question to the Fabric Data Agent which translates it "
            "to DAX and queries the semantic model. Returns the answer as text."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "Natural language business question.",
                },
            },
            "required": ["question"],
        },
    },
}


def execute(arguments: dict) -> str:
    """Run the Fabric Data Agent query and return the result."""
    question = arguments["question"]
    service = DataAgentService()
    return asyncio.run(service.ask(question))
