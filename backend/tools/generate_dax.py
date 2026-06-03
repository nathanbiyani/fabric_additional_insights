"""Tool 2: Generate a DAX query and parse it to extract dimensions, filters, and metric."""

import json
import re

from backend.connectors.foundry_client import get_openai_client
from backend.connectors.schema_cache import (
    get_schema_context,
    get_rules,
    get_dax_to_short,
    find_closest_value,
)
from backend.config import FOUNDRY_MODEL

def _build_system_prompt() -> str:
    """Build the system prompt dynamically from the schema cache."""
    return (
        "You are a DAX query generator for the semantic model.\n\n"
        f"{get_schema_context()}\n\n"
        f"{get_rules()}"
    )


# Known metric patterns in DAX measure expressions.
_METRIC_PATTERNS = {
    "Sales Amount": re.compile(r"Sales.Amount", re.IGNORECASE),
    "Order Quantity": re.compile(r"Order.Quantity", re.IGNORECASE),
    "Unit Price": re.compile(r"Unit.Price(?!.Discount)", re.IGNORECASE),
    "Extended Amount": re.compile(r"Extended.Amount", re.IGNORECASE),
    "Total Product Cost": re.compile(r"Total.Product.Cost", re.IGNORECASE),
    "Product Standard Cost": re.compile(r"Product.Standard.Cost", re.IGNORECASE),
    "Unit Price Discount Pct": re.compile(r"Unit.Price.Discount", re.IGNORECASE),
}

SCHEMA = {
    "type": "function",
    "function": {
        "name": "generate_dax",
        "description": (
            "Generate a DAX query from a natural-language business question "
            "and parse it to extract the primary dimension, filters, and metric. "
            "Returns structured JSON with primary_dimension, filters, metric, "
            "and the raw dax_query. Does NOT execute the query."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The user's business question to translate into DAX.",
                },
            },
            "required": ["question"],
        },
    },
}


def _strip_fences(text: str) -> str:
    """Remove markdown code fences if present."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines).strip()
    return text


def _parse_dimensions(dax: str) -> list[str]:
    """Extract GROUP BY dimension columns from SUMMARIZECOLUMNS arguments."""
    dax_to_short = get_dax_to_short()
    dims = []
    for dax_ref, short in dax_to_short.items():
        summarize_match = re.search(r"SUMMARIZECOLUMNS\s*\((.+)", dax, re.DOTALL | re.IGNORECASE)
        if not summarize_match:
            continue
        body = summarize_match.group(1)
        # Find the position of first FILTER or first quoted measure alias
        filter_pos = len(body)
        for marker in ["FILTER(", "FILTER (", '"MetricValue"', '"Metric Value"']:
            idx = body.upper().find(marker.upper())
            if idx != -1 and idx < filter_pos:
                filter_pos = idx
        group_section = body[:filter_pos]
        if dax_ref in group_section and short not in dims:
            dims.append(short)
    return dims


def _parse_filters(dax: str) -> dict[str, str]:
    """Extract FILTER clauses, validate values against cache, return column→value pairs."""
    dax_to_short = get_dax_to_short()
    filters = {}
    pattern = re.compile(
        r"FILTER\s*\(\s*"
        r"(?:ALL\s*\(\s*)?"          # optional ALL(
        r"[^,]+,\s*"                 # table reference
        r"([^=]+?)\s*=\s*\"([^\"]+)\"",  # column = "value"
        re.IGNORECASE,
    )
    for match in pattern.finditer(dax):
        col_ref = match.group(1).strip()
        value = match.group(2).strip()
        short = dax_to_short.get(col_ref, col_ref)
        # Validate/correct the value against the cache
        corrected = find_closest_value(short, value)
        filters[short] = corrected if corrected else value
    return filters


def _parse_metric(dax: str) -> str:
    """Identify the metric from the measure expression in the DAX query."""
    for metric_name, pattern in _METRIC_PATTERNS.items():
        if pattern.search(dax):
            return metric_name
    return "Sales Amount"  # safe default


def execute(arguments: dict) -> str:
    """Generate DAX via LLM and parse it to extract structured components."""
    question = arguments["question"]

    client = get_openai_client()
    resp = client.chat.completions.create(
        model=FOUNDRY_MODEL,
        messages=[
            {"role": "system", "content": _build_system_prompt()},
            {"role": "user", "content": question},
        ],
        max_completion_tokens=1024,
    )

    dax_query = _strip_fences(resp.choices[0].message.content or "")
    dimensions = _parse_dimensions(dax_query)
    filters = _parse_filters(dax_query)
    metric = _parse_metric(dax_query)

    return json.dumps({
        "dax_query": dax_query,
        "primary_dimension": dimensions[0] if dimensions else None,
        "all_dimensions": dimensions,
        "filters": filters,
        "metric": metric,
    })
