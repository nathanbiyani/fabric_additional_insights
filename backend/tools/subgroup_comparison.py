"""Tool 3: Run subgroup comparison — grouped DAX queries + z-score outlier detection."""

import json
import statistics

from backend.connectors.semantic_model import run_dax
from backend.connectors.schema_cache import get_dax_to_short, get_column_cardinality


def _to_dax_col(short: str) -> str | None:
    """Convert a short name like 'Product[Category]' to DAX form like \"'Product'[Category]\".

    Returns None if the column isn't in the schema cache.
    """
    mapping = get_dax_to_short()
    # get_dax_to_short maps DAX→short; we need short→DAX (reverse lookup).
    for dax_ref, s in mapping.items():
        if s == short and dax_ref != short:  # skip identity entries
            return dax_ref
    return None

# Maps metric names to their DAX aggregate expression.
_METRIC_AGG = {
    "Sales Amount": "SUM('Sales'[Sales Amount])",
    "Order Quantity": "SUM('Sales'[Order Quantity])",
    "Unit Price": "AVERAGE('Sales'[Unit Price])",
    "Extended Amount": "SUM('Sales'[Extended Amount])",
    "Total Product Cost": "SUM('Sales'[Total Product Cost])",
    "Product Standard Cost": "SUM('Sales'[Product Standard Cost])",
    "Unit Price Discount Pct": "AVERAGE('Sales'[Unit Price Discount Pct])",
}

SCHEMA = {
    "type": "function",
    "function": {
        "name": "run_subgroup_comparison",
        "description": (
            "Run grouped DAX queries across comparison dimensions, compute "
            "z-scores for each subgroup, and return outliers. "
            "Pass the full generate_dax result as-is (do NOT decompose it) "
            "plus your chosen orthogonal comparison dimensions."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "generate_dax_result": {
                    "type": "string",
                    "description": (
                        "The COMPLETE JSON string returned by generate_dax. "
                        "Pass the entire tool output as-is — do NOT extract or rewrite fields."
                    ),
                },
                "comparison_dimensions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Orthogonal dimension columns to compare against. "
                        "Must NOT include the primary_dimension or filter columns from generate_dax."
                    ),
                },
            },
            "required": ["generate_dax_result", "comparison_dimensions"],
        },
    },
}


def _build_dax(dimension: str, metric: str, filters: dict, primary_dimension: str | None = None) -> str:
    """Build a SUMMARIZECOLUMNS DAX query for one dimension, optionally cross-tabulated with a primary dimension."""
    dim_col = _to_dax_col(dimension)
    if not dim_col:
        raise ValueError(f"Unknown dimension: {dimension}")
    agg_expr = _METRIC_AGG.get(metric, f"SUM('Sales'[{metric}])")

    # Build column list: primary dimension first (if provided), then the comparison dimension.
    columns = []
    if primary_dimension and primary_dimension != dimension:
        pri_col = _to_dax_col(primary_dimension)
        if pri_col:
            columns.append(pri_col)
    columns.append(dim_col)

    filter_clauses = []
    for col, value in filters.items():
        dax_col = _to_dax_col(col) or f"'{col}'"
        filter_clauses.append(f"FILTER(ALL({dax_col}), {dax_col} = \"{value}\")")

    filters_str = ",\n    ".join(filter_clauses)
    if filters_str:
        filters_str = ",\n    " + filters_str

    columns_str = ",\n    ".join(columns)

    return f"""EVALUATE
SUMMARIZECOLUMNS(
    {columns_str}{filters_str},
    "MetricValue", {agg_expr}
)"""


def _adaptive_threshold(n: int) -> float:
    """Stricter with more groups, lenient with fewer."""
    if n <= 5:
        return 1.0
    elif n <= 10:
        return 1.5
    return 2.0


def _compute_outliers(rows: list[dict], dimension: str, primary_dimension: str | None = None) -> list[dict]:
    """Compute z-scores by grouping on the comparison dimension and scoring across primary values.

    For a Country × Year cross-tab, groups by Year and z-scores across countries
    within each year. Answers: "Which country was unusual in FY2020?"
    """
    if len(rows) < 3:
        return []

    # Identify the column keys (everything except [MetricValue]).
    non_metric_keys = [k for k in rows[0].keys() if k != "[MetricValue]"]
    primary_key = non_metric_keys[0] if primary_dimension and len(non_metric_keys) > 1 else None
    comp_key = non_metric_keys[-1]

    # Group rows by comparison dimension value (or a single group if no primary).
    from collections import defaultdict
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        gk = r.get(comp_key, "") if primary_key else "__all__"
        groups[gk].append(r)

    outliers = []
    for group_label, group_rows in groups.items():
        values = [r.get("[MetricValue]", 0) or 0 for r in group_rows]
        if len(values) < 3:
            continue
        mean = statistics.mean(values)
        stdev = statistics.stdev(values)
        if stdev == 0:
            continue
        threshold = _adaptive_threshold(len(values))

        for row in group_rows:
            val = row.get("[MetricValue]", 0) or 0
            z = (val - mean) / stdev
            if abs(z) > threshold:
                pct_dev = ((val - mean) / mean * 100) if mean else 0
                entry = {
                    "dimension": dimension,
                    "value": group_label,
                    "metric_value": round(val, 2),
                    "group_mean": round(mean, 2),
                    "z_score": round(z, 2),
                    "pct_deviation": round(pct_dev, 1),
                }
                if primary_key:
                    entry["primary_value"] = row.get(primary_key, "")
                outliers.append(entry)

    outliers.sort(key=lambda x: abs(x["z_score"]), reverse=True)
    return outliers


def execute(arguments: dict) -> str:
    """Run subgroup comparison across all dimensions and return outliers as JSON."""
    # Parse the generate_dax result blob — the LLM passes it as-is.
    raw_dax_result = arguments.get("generate_dax_result", "{}")
    try:
        dax_result = json.loads(raw_dax_result) if isinstance(raw_dax_result, str) else raw_dax_result
    except (json.JSONDecodeError, TypeError):
        return json.dumps({"error": "generate_dax_result is not valid JSON"})

    metric = dax_result.get("metric")
    filters = dax_result.get("filters", {})
    primary_dimension = dax_result.get("primary_dimension")
    dimensions = arguments["comparison_dimensions"]

    if not metric:
        return json.dumps({"error": "metric missing — generate_dax_result must contain 'metric'"})

    # Cardinality guardrail: drop dimensions that are too sparse for meaningful z-scores.
    MAX_CARDINALITY = 50
    filtered_dims = []
    for dim in dimensions:
        if _to_dax_col(dim) is None:
            continue
        card = get_column_cardinality(dim)
        if card is not None and card > MAX_CARDINALITY:
            continue
        filtered_dims.append(dim)

    all_outliers = []
    for dim in filtered_dims:
        dax = _build_dax(dim, metric, filters, primary_dimension)
        rows = run_dax(dax)
        outliers = _compute_outliers(rows, dim, primary_dimension)
        all_outliers.extend(outliers)

    all_outliers.sort(key=lambda x: abs(x["z_score"]), reverse=True)
    return json.dumps(all_outliers)
