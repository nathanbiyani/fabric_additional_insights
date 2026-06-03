"""Lazy cache of semantic model metadata, populated from COLUMNSTATISTICS and DISTINCT queries."""

import logging

from backend.connectors.semantic_model import run_dax

logger = logging.getLogger(__name__)

# Cardinality threshold: columns at or below this are [GROUP], above are [ID].
_GROUP_THRESHOLD = 50

# Internal/bridge tables to exclude from the schema context.
_SKIP_TABLE_PATTERNS = ("DateTableTemplate", "LocalDateTable", "Sales Territory")

# Hardcoded relationships (not available via Execute Queries API).
_RELATIONSHIPS = """\
Relationships:
  Sales[ProductKey] -> Product[ProductKey]
  Sales[CustomerKey] -> Customer[CustomerKey]
  Sales[ResellerKey] -> Reseller[ResellerKey]
  Sales[OrderDateKey] -> Date[DateKey]"""

# Hardcoded rules appended to the schema context.
_RULES = """\
Rules:
- Generate a single EVALUATE query using SUMMARIZECOLUMNS.
- Only group by columns marked [GROUP] in the schema. Never group by [ID] columns.
- Use FILTER() with exact column = "value" for constraints the user mentions \
(e.g. "bikes" -> FILTER(Product, Product[Category] = "Bikes"), \
"mountain bikes" -> FILTER(Product, Product[Subcategory] = "Mountain Bikes")).
- Always use exact string matches. Never use CONTAINSSTRING or SEARCH for filtering.
- Group by the dimension the user asks to break down by.
- Always include a measure column aliased as "MetricValue".
- Add ORDER BY on MetricValue DESC unless the user asks for a specific order.
- Return ONLY the DAX query. No explanation, no markdown fences."""

# ---------------------------------------------------------------------------
# Cache state
# ---------------------------------------------------------------------------

# {table_name: [{name, cardinality, is_group, min, max}, ...]}
_column_metadata: dict[str, list[dict]] | None = None

# {"Table[Column]": ["value1", "value2", ...]}
_distinct_values: dict[str, list[str]] = {}

# Pre-built schema context string
_schema_context: str | None = None

# Pre-built DAX-ref-to-short mapping
_dax_to_short: dict[str, str] | None = None


def _load() -> None:
    """Query the semantic model and populate the cache."""
    global _column_metadata, _distinct_values, _schema_context, _dax_to_short

    logger.info("schema_cache: loading column metadata from semantic model")
    rows = run_dax("EVALUATE COLUMNSTATISTICS()")

    # Group by table, skip internal tables and RowNumber columns.
    tables: dict[str, list[dict]] = {}
    for r in rows:
        table = r["[Table Name]"]
        col = r["[Column Name]"]
        if any(p in table for p in _SKIP_TABLE_PATTERNS):
            continue
        if "RowNumber" in col:
            continue
        card = r.get("[Cardinality]", 0) or 0
        is_group = card <= _GROUP_THRESHOLD and card > 0
        tables.setdefault(table, []).append({
            "name": col,
            "cardinality": card,
            "is_group": is_group,
            "min": r.get("[Min]"),
            "max": r.get("[Max]"),
        })

    _column_metadata = tables

    # Fetch distinct values for all [GROUP] columns.
    _distinct_values = {}
    for table, cols in tables.items():
        for col_info in cols:
            if not col_info["is_group"]:
                continue
            col_name = col_info["name"]
            key = f"{table}[{col_name}]"
            try:
                dax_col = f"'{table}'[{col_name}]"
                distinct_rows = run_dax(f"EVALUATE DISTINCT({dax_col})")
                val_key = list(distinct_rows[0].keys())[0]
                vals = sorted(
                    [r[val_key] for r in distinct_rows if r[val_key] and r[val_key] != "[Not Applicable]"]
                )
                _distinct_values[key] = vals
            except Exception as e:
                logger.warning("schema_cache: failed to get DISTINCT for %s: %s", key, e)

    # Build the schema context string.
    _schema_context = _build_schema_context(tables)

    # Build DAX-to-short mapping.
    _dax_to_short = _build_dax_to_short(tables)

    logger.info(
        "schema_cache: loaded %d tables, %d GROUP columns with distinct values",
        len(tables),
        len(_distinct_values),
    )


def _build_schema_context(tables: dict[str, list[dict]]) -> str:
    """Build the LLM prompt schema text from metadata."""
    lines = [
        "Tables and columns in the semantic model.",
        "Columns marked [GROUP] are low-cardinality and suitable for SUMMARIZECOLUMNS grouping.",
        "Columns marked [ID] are high-cardinality identifiers — do NOT group by these.",
        "",
    ]

    for table, cols in tables.items():
        lines.append(f"{table}:")
        for c in cols:
            tag = "GROUP" if c["is_group"] else "ID"
            card = c["cardinality"]
            lines.append(f"  {c['name']} [{tag}, {card} values]")
        lines.append("")

    lines.append(_RELATIONSHIPS)
    return "\n".join(lines)


def _build_dax_to_short(tables: dict[str, list[dict]]) -> dict[str, str]:
    """Build mapping from DAX column refs to Table[Column] short names."""
    mapping = {}
    for table, cols in tables.items():
        for c in cols:
            col_name = c["name"]
            short = f"{table}[{col_name}]"
            # Quoted variant: 'Table'[Column]
            mapping[f"'{table}'[{col_name}]"] = short
            # Unquoted variant: Table[Column]
            mapping[short] = short
    return mapping


def _ensure_loaded() -> None:
    if _column_metadata is None:
        _load()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_schema_context() -> str:
    """Return the schema context string for the LLM prompt."""
    _ensure_loaded()
    return _schema_context  # type: ignore[return-value]


def get_rules() -> str:
    """Return the DAX generation rules."""
    return _RULES


def get_column_values(column: str) -> list[str]:
    """Return cached distinct values for a [GROUP] column, or empty list."""
    _ensure_loaded()
    return _distinct_values.get(column, [])


def get_dax_to_short() -> dict[str, str]:
    """Return the DAX column ref → short name mapping."""
    _ensure_loaded()
    return _dax_to_short  # type: ignore[return-value]


def get_all_group_columns() -> list[str]:
    """Return all Table[Column] keys that are [GROUP] columns."""
    _ensure_loaded()
    return list(_distinct_values.keys())


def get_column_cardinality(short_name: str) -> int | None:
    """Return the cardinality for a column given its short name (e.g. 'Customer[State-Province]').

    Returns None if the column isn't found in the cache.
    """
    _ensure_loaded()
    table = short_name.split("[")[0] if "[" in short_name else None
    col = short_name.split("[")[1].rstrip("]") if "[" in short_name else None
    if not table or not col or table not in _column_metadata:
        return None
    for c in _column_metadata[table]:
        if c["name"] == col:
            return c["cardinality"]
    return None


def find_closest_value(column: str, value: str) -> str | None:
    """Find the closest matching value in a column's distinct values.

    Returns exact match if found, case-insensitive match if found,
    or None if no reasonable match.
    """
    values = get_column_values(column)
    if not values:
        return None

    # Exact match
    if value in values:
        return value

    # Case-insensitive match
    lower_map = {v.lower(): v for v in values}
    if value.lower() in lower_map:
        return lower_map[value.lower()]

    # Substring match (e.g. "Mountain" matches "Mountain Bikes")
    for v in values:
        if value.lower() in v.lower() or v.lower() in value.lower():
            return v

    return None
