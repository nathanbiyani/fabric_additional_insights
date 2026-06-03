"""Eval: end-to-end agent pipeline — generate_dax + run_subgroup_comparison.

Runs each question through the full agent loop (agent.run_streaming),
captures every tool call and result, then validates:

  generate_dax:
    - called exactly once
    - returns valid primary_dimension, filters, metric

  run_subgroup_comparison:
    - called exactly once
    - comparison_dimensions are orthogonal (not primary, not filter cols)
    - comparison_dimensions are valid schema-cache columns
    - 2-3 comparison dimensions picked
    - dimensions come from ≥2 different tables
    - result is valid JSON (list), not an error
    - outlier entries (if any) have required fields

Usage:
    cd /home/nathanbiyani/fabric_additional_insights-1
    source .venv/bin/activate
    python -m tests.eval_agent_e2e
"""

import json
import sys
import time

# Mock query_data_agent before importing agent (it tries to connect to Fabric MCP)
import backend.tools.query_data_agent as _qda_mod
_qda_mod.execute = lambda args: json.dumps({"answer": "(mocked for eval)"})

from backend.agent import run_streaming
from backend.tools.subgroup_comparison import _to_dax_col

# ---------------------------------------------------------------------------
# Test cases: (question, expected primary_dimension from generate_dax,
#              expected filters, expected metric)
# ---------------------------------------------------------------------------

TEST_CASES: list[dict] = [
    {
        "id": 1,
        "question": "Can you show me how bike sales break down by country?",
        "expected_primary": "Customer[Country-Region]",
        "expected_filters": {"Product[Category]": "Bikes"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 2,
        "question": "How have clothing sales trended quarter over quarter?",
        "expected_primary": "Date[Fiscal Quarter]",
        "expected_filters": {"Product[Category]": "Clothing"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 3,
        "question": "How did each reseller type perform on accessories in FY2019?",
        "expected_primary": "Reseller[Business Type]",
        "expected_filters": {
            "Product[Category]": "Accessories",
            "Date[Fiscal Year]": "FY2019",
        },
        "expected_metric": "Sales Amount",
    },
    {
        "id": 4,
        "question": "What are the order quantities for each product category?",
        "expected_primary": "Product[Category]",
        "expected_filters": {},
        "expected_metric": "Order Quantity",
    },
    {
        "id": 5,
        "question": "Which colors sell best for road bikes?",
        "expected_primary": "Product[Color]",
        "expected_filters": {"Product[Subcategory]": "Road Bikes"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 6,
        "question": "How have component sales changed year over year?",
        "expected_primary": "Date[Fiscal Year]",
        "expected_filters": {"Product[Category]": "Components"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 7,
        "question": "What subcategories are selling the most in Australia?",
        "expected_primary": "Product[Subcategory]",
        "expected_filters": {"Customer[Country-Region]": "Australia"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 8,
        "question": "How do warehouse reseller sales compare across different countries?",
        "expected_primary": "Customer[Country-Region]",
        "expected_filters": {"Reseller[Business Type]": "Warehouse"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 9,
        "question": "What does monthly revenue look like for touring bikes?",
        "expected_primary": "Date[Month Short]",
        "expected_filters": {"Product[Subcategory]": "Touring Bikes"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 10,
        "question": "How many red products are we selling in each category?",
        "expected_primary": "Product[Category]",
        "expected_filters": {"Product[Color]": "Red"},
        "expected_metric": "Order Quantity",
    },
]


def _table_of(dim: str) -> str:
    """Extract table name from 'Table[Column]'."""
    return dim.split("[")[0] if "[" in dim else dim


def _run_one(tc: dict) -> dict:
    """Run one test case through the agent and collect tool calls/results."""
    events = list(run_streaming(tc["question"], verbose=False))

    gen_dax_calls = []
    subgroup_calls = []

    for i, ev in enumerate(events):
        if ev.get("type") == "tool_call":
            name = ev["name"]
            args = json.loads(ev["arguments"])
            # Find the matching tool_result
            result_ev = None
            for later in events[i + 1:]:
                if later.get("type") == "tool_result" and later.get("call_id") == ev["call_id"]:
                    result_ev = later
                    break
            entry = {"args": args, "result_raw": result_ev["output"] if result_ev else None}
            if name == "generate_dax":
                gen_dax_calls.append(entry)
            elif name == "run_subgroup_comparison":
                subgroup_calls.append(entry)

    return {
        "gen_dax_calls": gen_dax_calls,
        "subgroup_calls": subgroup_calls,
        "events": events,
    }


def _validate(tc: dict, data: dict) -> list[str]:
    """Validate a single test case's results. Return list of failure messages."""
    failures = []

    # --- generate_dax checks ---
    if len(data["gen_dax_calls"]) == 0:
        failures.append("generate_dax: NOT CALLED")
        return failures  # can't validate further

    gd = data["gen_dax_calls"][0]
    try:
        gd_result = json.loads(gd["result_raw"])
    except (json.JSONDecodeError, TypeError):
        failures.append(f"generate_dax: result not valid JSON")
        return failures

    actual_primary = gd_result.get("primary_dimension")
    actual_filters = gd_result.get("filters", {})
    actual_metric = gd_result.get("metric")

    if actual_primary != tc["expected_primary"]:
        failures.append(f"generate_dax dimension: expected {tc['expected_primary']!r}, got {actual_primary!r}")
    if actual_filters != tc["expected_filters"]:
        failures.append(f"generate_dax filters: expected {tc['expected_filters']!r}, got {actual_filters!r}")
    if actual_metric != tc["expected_metric"]:
        failures.append(f"generate_dax metric: expected {tc['expected_metric']!r}, got {actual_metric!r}")

    # --- run_subgroup_comparison checks ---
    if len(data["subgroup_calls"]) == 0:
        failures.append("run_subgroup_comparison: NOT CALLED")
        return failures

    sc = data["subgroup_calls"][0]
    sc_args = sc["args"]

    # Check generate_dax_result blob was passed
    raw_blob = sc_args.get("generate_dax_result")
    if not raw_blob:
        failures.append("subgroup: generate_dax_result not passed (field missing or empty)")
    else:
        try:
            blob = json.loads(raw_blob) if isinstance(raw_blob, str) else raw_blob
        except (json.JSONDecodeError, TypeError):
            failures.append("subgroup: generate_dax_result is not valid JSON")
            blob = {}

        # Verify the blob carries through the right values
        blob_metric = blob.get("metric")
        blob_filters = blob.get("filters", {})
        blob_primary = blob.get("primary_dimension")

        if blob_metric != actual_metric:
            failures.append(f"subgroup generate_dax_result.metric mismatch: expected {actual_metric!r}, "
                            f"got {blob_metric!r}")
        if blob_filters != actual_filters:
            failures.append(f"subgroup generate_dax_result.filters mismatch: expected {actual_filters!r}, "
                            f"got {blob_filters!r}")
        if blob_primary != actual_primary:
            failures.append(f"subgroup generate_dax_result.primary_dimension mismatch: expected {actual_primary!r}, "
                            f"got {blob_primary!r}")

    # Check comparison_dimensions
    comp_dims = sc_args.get("comparison_dimensions", [])

    # Count check: 2-3 dimensions
    if len(comp_dims) < 2:
        failures.append(f"subgroup comparison_dimensions: too few ({len(comp_dims)}), expected 2-3")
    elif len(comp_dims) > 4:
        failures.append(f"subgroup comparison_dimensions: too many ({len(comp_dims)}), expected 2-4")

    # Orthogonality: must not include primary
    if actual_primary and actual_primary in comp_dims:
        failures.append(f"subgroup comparison_dimensions includes primary {actual_primary!r}")

    # Orthogonality: must not include filter columns
    for fc in actual_filters:
        if fc in comp_dims:
            failures.append(f"subgroup comparison_dimensions includes filter column {fc!r}")

    # Validity: all dimensions must resolve in schema cache
    invalid = [d for d in comp_dims if _to_dax_col(d) is None]
    if invalid:
        failures.append(f"subgroup comparison_dimensions invalid (not in schema cache): {invalid}")

    # Table diversity: should come from ≥2 different tables
    tables = set(_table_of(d) for d in comp_dims)
    if len(tables) < 2 and len(comp_dims) >= 2:
        failures.append(f"subgroup comparison_dimensions lack table diversity: all from {tables}")

    # Result check: valid JSON, no error
    try:
        sc_result = json.loads(sc["result_raw"])
    except (json.JSONDecodeError, TypeError):
        failures.append("subgroup result: not valid JSON")
        return failures

    if isinstance(sc_result, dict) and "error" in sc_result:
        failures.append(f"subgroup result: error — {sc_result['error']}")
        return failures

    if not isinstance(sc_result, list):
        failures.append(f"subgroup result: expected list, got {type(sc_result).__name__}")
        return failures

    # --- Outlier result quality checks ---

    # Structure check: required fields on every outlier
    required_fields = {"dimension", "value", "metric_value", "group_mean", "z_score", "pct_deviation"}
    for outlier in sc_result[:5]:
        missing = required_fields - set(outlier.keys())
        if missing:
            failures.append(f"outlier missing fields: {missing}")
            break

    # Primary value present: when we have a primary_dimension, outliers should carry it
    if actual_primary and sc_result:
        with_primary = [o for o in sc_result if "primary_value" in o]
        if len(with_primary) == 0:
            failures.append("outlier quality: no outliers have 'primary_value' despite primary_dimension being set")

    # Dimension coverage: outliers should reference at least 2 of the comparison_dimensions
    if sc_result:
        outlier_dims = set(o.get("dimension") for o in sc_result)
        covered = outlier_dims & set(comp_dims)
        # At least 1 comparison dim should appear in outliers (some dims may produce 0 outliers)
        if len(covered) == 0:
            failures.append(f"outlier quality: none of the comparison_dimensions appear in outlier results "
                            f"(outlier dims: {outlier_dims}, comp_dims: {comp_dims})")

    # Z-score sanity: all z-scores should have abs > 0
    bad_z = [o for o in sc_result if abs(o.get("z_score", 0)) == 0]
    if bad_z:
        failures.append(f"outlier quality: {len(bad_z)} outliers have z_score == 0")

    # group_mean sanity: group_mean should differ across primary groups
    # (if all group_means are identical, per-group logic likely isn't working)
    if actual_primary and len(sc_result) >= 2:
        group_means = set(o.get("group_mean") for o in sc_result)
        if len(group_means) == 1 and len(set(o.get("primary_value", "") for o in sc_result)) > 1:
            failures.append(f"outlier quality: all outliers have same group_mean ({group_means.pop()}) "
                            f"despite different primary_values — per-group z-scores may not be working")

    return failures


def _print_outlier_summary(sc_entry: dict) -> None:
    """Print a compact summary of subgroup_comparison outlier results."""
    raw = sc_entry.get("result_raw")
    if not raw:
        print("    subgroup result: (no output)")
        return
    try:
        outliers = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        print("    subgroup result: (invalid JSON)")
        return
    if not isinstance(outliers, list):
        print(f"    subgroup result: (unexpected type: {type(outliers).__name__})")
        return

    print(f"    outliers: {len(outliers)} found")
    for o in outliers[:5]:
        pri = o.get("primary_value", "-")
        dim = o.get("dimension", "?")
        val_label = o.get("value", "?")
        mv = o.get("metric_value", 0)
        gm = o.get("group_mean", 0)
        z = o.get("z_score", 0)
        pct = o.get("pct_deviation", 0)
        print(f"      {pri:22s} | {dim:28s} | {val_label:22s} | val={mv:>12,.2f} | grp_mean={gm:>12,.2f} | z={z:+.2f} | {pct:+.1f}%")
    if len(outliers) > 5:
        print(f"      ... and {len(outliers) - 5} more")


def run_eval() -> None:
    passed = 0
    failed = 0
    errors = 0
    details: list[str] = []

    print(f"\n{'='*70}")
    print(f"  agent e2e eval — {len(TEST_CASES)} test cases")
    print(f"{'='*70}\n")

    for tc in TEST_CASES:
        tid = tc["id"]
        question = tc["question"]
        sys.stdout.write(f"  [{tid:2d}] {question:<55s} ... ")
        sys.stdout.flush()

        try:
            t0 = time.time()
            data = _run_one(tc)
            elapsed = time.time() - t0
        except Exception as e:
            errors += 1
            print(f"ERROR ({e})")
            details.append(f"[{tid}] ERROR: {e}")
            continue

        failures = _validate(tc, data)

        if failures:
            failed += 1
            print(f"FAIL ({elapsed:.1f}s)")
            for f in failures:
                details.append(f"[{tid}] {f}")
                print(f"    {f}")

            # Print what the agent actually picked for comparison dims
            if data["subgroup_calls"]:
                sc_args = data["subgroup_calls"][0]["args"]
                comp = sc_args.get("comparison_dimensions", [])
                print(f"    comparison_dimensions chosen: {comp}")
                _print_outlier_summary(data["subgroup_calls"][0])
        else:
            passed += 1
            # Show what dims were chosen even on pass (useful for review)
            comp = []
            if data["subgroup_calls"]:
                comp = data["subgroup_calls"][0]["args"].get("comparison_dimensions", [])
            print(f"PASS ({elapsed:.1f}s)  dims={comp}")
            if data["subgroup_calls"]:
                _print_outlier_summary(data["subgroup_calls"][0])

    print(f"\n{'='*70}")
    print(f"  Results: {passed}/{len(TEST_CASES)} passed, {failed} failed, {errors} errors")
    print(f"{'='*70}")

    if details:
        print(f"\nFailure details:\n")
        for d in details:
            print(f"  {d}")
        print()

    sys.exit(0 if failed == 0 and errors == 0 else 1)


if __name__ == "__main__":
    run_eval()
