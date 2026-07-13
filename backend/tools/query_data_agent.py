"""Tool 1: Answer a business question by generating DAX and executing it."""

import json

from backend.connectors.semantic_model import run_dax
from backend.tools.generate_dax import execute as generate_dax_execute

SCHEMA = {
    "type": "function",
    "function": {
        "name": "query_data_agent",
        "description": (
            "Answer a business question about AdventureWorks sales data. "
            "Generates a DAX query and executes it against the semantic model. "
            "Returns the answer as text."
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
    """Generate DAX from the question, execute it, and return results as text."""
    question = arguments["question"]

    # Step 1: Generate DAX
    dax_json = generate_dax_execute({"question": question})
    dax_result = json.loads(dax_json)
    dax_query = dax_result.get("dax_query", "")

    if not dax_query:
        return "Could not generate a DAX query for this question."

    # Step 2: Execute DAX via Power BI REST API
    rows = run_dax(dax_query)

    if not rows:
        return "The query returned no results."

    # Step 3: Format as readable text
    lines = []
    for row in rows[:50]:  # cap output
        parts = []
        for k, v in row.items():
            col = k.strip("[]")
            parts.append(f"{col}: {v}")
        lines.append(", ".join(parts))

    header = f"Results ({len(rows)} rows"
    if len(rows) > 50:
        header += ", showing first 50"
    header += "):"

    return header + "\n" + "\n".join(lines)
