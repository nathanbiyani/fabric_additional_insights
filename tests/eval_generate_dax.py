"""Eval: test generate_dax end-to-end with natural-language questions.

Runs each question through generate_dax.execute(), checks that the parsed
primary_dimension, filters, and metric match expectations.

Usage:
    cd /home/nathanbiyani/fabric_additional_insights-1
    source .venv/bin/activate
    python -m tests.eval_generate_dax
"""

import json
import sys
import time

from backend.tools.generate_dax import execute

# ---------------------------------------------------------------------------
# Test cases: (question, expected_dimension, expected_filters, expected_metric)
#
# expected_filters uses short column names as keys, e.g. "Product[Category]"
# expected_dimension uses the same format, e.g. "Customer[Country-Region]"
# ---------------------------------------------------------------------------

TEST_CASES: list[dict] = [
    {
        "id": 1,
        "question": "how do component sales break down by month?",
        "expected_dimension": "Date[Month Short]",
        "expected_filters": {"Product[Category]": "Components"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 2,
        "question": "which colors sell best for road bikes?",
        "expected_dimension": "Product[Color]",
        "expected_filters": {"Product[Subcategory]": "Road Bikes"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 3,
        "question": "compare reseller types for bike sales in FY2019",
        "expected_dimension": "Reseller[Business Type]",
        "expected_filters": {
            "Product[Category]": "Bikes",
            "Date[Fiscal Year]": "FY2019",
        },
        "expected_metric": "Sales Amount",
    },
    {
        "id": 4,
        "question": "total order quantity by country for clothing",
        "expected_dimension": "Customer[Country-Region]",
        "expected_filters": {"Product[Category]": "Clothing"},
        "expected_metric": "Order Quantity",
    },
    {
        "id": 5,
        "question": "quarterly revenue from helmets",
        "expected_dimension": "Date[Fiscal Quarter]",
        "expected_filters": {"Product[Subcategory]": "Helmets"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 6,
        "question": "internet vs reseller channel sales",
        "expected_dimension": "Sales Order[Channel]",
        "expected_filters": {},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 7,
        "question": "accessories revenue by subcategory in FY2020",
        "expected_dimension": "Product[Subcategory]",
        "expected_filters": {
            "Product[Category]": "Accessories",
            "Date[Fiscal Year]": "FY2020",
        },
        "expected_metric": "Sales Amount",
    },
    {
        "id": 8,
        "question": "how many touring bikes were sold in each country?",
        "expected_dimension": "Customer[Country-Region]",
        "expected_filters": {"Product[Subcategory]": "Touring Bikes"},
        "expected_metric": "Order Quantity",
    },
    {
        "id": 9,
        "question": "specialty bike shop sales by fiscal year",
        "expected_dimension": "Date[Fiscal Year]",
        "expected_filters": {"Reseller[Business Type]": "Specialty Bike Shop"},
        "expected_metric": "Sales Amount",
    },
    {
        "id": 10,
        "question": "red product sales across categories",
        "expected_dimension": "Product[Category]",
        "expected_filters": {"Product[Color]": "Red"},
        "expected_metric": "Sales Amount",
    },
]


def _check(label: str, expected, actual) -> tuple[bool, str]:
    """Return (passed, detail_message)."""
    if expected == actual:
        return True, ""
    return False, f"  {label}: expected {expected!r}, got {actual!r}"


def run_eval() -> None:
    passed = 0
    failed = 0
    errors = 0
    details: list[str] = []

    print(f"\n{'='*70}")
    print(f"  generate_dax eval — {len(TEST_CASES)} test cases")
    print(f"{'='*70}\n")

    for tc in TEST_CASES:
        tid = tc["id"]
        question = tc["question"]
        sys.stdout.write(f"  [{tid:2d}] {question:<50s} ... ")
        sys.stdout.flush()

        try:
            t0 = time.time()
            raw = execute({"question": question})
            elapsed = time.time() - t0
            result = json.loads(raw)
        except Exception as e:
            errors += 1
            print(f"ERROR ({e})")
            details.append(f"[{tid}] ERROR: {e}")
            continue

        failures: list[str] = []

        # Check primary_dimension
        ok, msg = _check("dimension", tc["expected_dimension"], result.get("primary_dimension"))
        if not ok:
            failures.append(msg)

        # Check filters
        ok, msg = _check("filters", tc["expected_filters"], result.get("filters", {}))
        if not ok:
            failures.append(msg)

        # Check metric
        ok, msg = _check("metric", tc["expected_metric"], result.get("metric"))
        if not ok:
            failures.append(msg)

        if failures:
            failed += 1
            print(f"FAIL ({elapsed:.1f}s)")
            detail_block = "\n".join(failures)
            dax_preview = result.get("dax_query", "")[:200]
            details.append(
                f"[{tid}] FAIL: {question}\n"
                f"{detail_block}\n"
                f"  DAX: {dax_preview}..."
            )
        else:
            passed += 1
            print(f"PASS ({elapsed:.1f}s)")

    # Summary
    total = passed + failed + errors
    print(f"\n{'='*70}")
    print(f"  Results: {passed}/{total} passed, {failed} failed, {errors} errors")
    print(f"{'='*70}")

    if details:
        print("\nFailure details:\n")
        for d in details:
            print(d)
            print()

    sys.exit(0 if (failed == 0 and errors == 0) else 1)


if __name__ == "__main__":
    run_eval()
