"""E2E conversation history tests — hits real APIs, isolated history per test."""

import json
import time
import sys

from backend.agent import run_streaming


def run_turn(question, history=None):
    """Run one full turn, return (answer, tool_calls_list)."""
    answer = ""
    tools = []
    for ev in run_streaming(question, history=history, verbose=False):
        t = ev["type"]
        if t == "tool_call":
            args = json.loads(ev["arguments"])
            tools.append({"name": ev["name"], "args": args})
        elif t == "answer":
            answer += ev["content"]
    return answer, tools


def first_question(tools):
    """Extract the 'question' arg from the first tool call."""
    if not tools:
        return ""
    return tools[0]["args"].get("question", "")


# ── Test definitions ────────────────────────────────────────────────
# Each test is fully self-contained: it builds its own history from
# its own Turn 1 answer.  No state carries between tests.

TESTS = [
    # 1. Filter follow-up — "that" should resolve to bike sales
    {
        "name": "Filter follow-up",
        "turn1": "What are bike sales by year?",
        "turn2": "Now filter that to just Australia",
        "check_keywords": ["australia", "bike"],
    },
    # 2. Drill into insight — "red ones" needs prior color context
    {
        "name": "Drill into color",
        "turn1": "What colors sell best for road bikes?",
        "turn2": "Tell me more about the red ones",
        "check_keywords": ["red"],
    },
    # 3. Change dimension — "instead" implies replacing prior dimension
    {
        "name": "Change dimension",
        "turn1": "What are total sales by country?",
        "turn2": "Now show me by subcategory instead",
        "check_keywords": ["subcategory"],
    },
    # 4. Narrow timeframe
    {
        "name": "Narrow timeframe",
        "turn1": "How have clothing sales trended over the years?",
        "turn2": "Just show me FY2019 and FY2020",
        "check_keywords": ["2019", "2020", "clothing"],
    },
    # 5. Ask why
    {
        "name": "Ask why",
        "turn1": "What are accessory sales by year?",
        "turn2": "Why did FY2018 have lower sales than FY2019?",
        "check_keywords": ["2018", "accessor"],
    },
    # 6. Compare categories
    {
        "name": "Compare to clothing",
        "turn1": "What are bike sales by year?",
        "turn2": "How does that compare to clothing?",
        "check_keywords": ["clothing"],
    },
    # 7. Independent question — should NOT need history context
    {
        "name": "Independent question",
        "turn1": "What are bike sales by year?",
        "turn2": "What products are selling best in Germany?",
        "check_keywords": ["germany"],
    },
    # 8. Pronoun resolution — "those" = subcategories in Australia
    {
        "name": "Pronoun resolution",
        "turn1": "What subcategories sell the most in Australia?",
        "turn2": "Break those down by year",
        "check_keywords": ["australia", "year"],
    },
    # 9. Isolation proof — Turn 2 of THIS test should have NO
    #    knowledge of tests 1-8. We ask about something that only
    #    makes sense with this test's Turn 1.
    {
        "name": "Isolation proof",
        "turn1": "What are Mountain Bike sales in Canada?",
        "turn2": "Now compare that to the United States",
        "check_keywords": ["mountain bike", "united states"],
    },
    # 10. No history baseline — single turn, no follow-up
    {
        "name": "No history baseline",
        "turn1": None,
        "turn2": "What are the top selling product subcategories?",
        "check_keywords": ["subcategor", "top", "sell"],
    },
]


def main():
    passed = 0
    failed = 0
    results = []

    for i, test in enumerate(TESTS, 1):
        name = test["name"]
        print(f"\n{'─' * 60}")
        print(f"Test {i}/10: {name}")
        t0 = time.time()

        # ── Turn 1 (build history) ──────────────────────────────
        history = []  # <-- fresh history every test
        if test["turn1"]:
            print(f"  Turn 1: {test['turn1']}")
            a1, t1 = run_turn(test["turn1"])
            history = [
                {"role": "user", "content": test["turn1"]},
                {"role": "assistant", "content": a1},
            ]
            print(f"  Answer 1: {a1[:120]}...")
            print(f"  (history size: {len(history)} messages)")

        # ── Turn 2 (follow-up with isolated history) ────────────
        print(f"  Turn 2: {test['turn2']}")
        h = history if history else None
        a2, t2 = run_turn(test["turn2"], history=h)

        q = first_question(t2).lower()
        elapsed = time.time() - t0

        print(f"  → Tool question: {q}")
        print(f"  → Answer: {a2[:120]}...")
        print(f"  ({elapsed:.1f}s)")

        # ── Check ───────────────────────────────────────────────
        # At least one keyword must appear in the tool question OR answer
        search_text = f"{q} {a2.lower()}"
        matched = [kw for kw in test["check_keywords"] if kw.lower() in search_text]
        ok = len(matched) > 0

        if ok:
            print(f"  ✓ PASSED (matched: {matched})")
            passed += 1
        else:
            print(f"  ✗ FAILED — expected one of {test['check_keywords']}")
            print(f"    tool question: {q}")
            failed += 1

        results.append({"test": name, "passed": ok, "elapsed": elapsed})

    # ── Summary ─────────────────────────────────────────────────
    print(f"\n{'═' * 60}")
    print(f"Results: {passed}/10 passed, {failed}/10 failed")
    print(f"{'═' * 60}")
    for r in results:
        status = "✓" if r["passed"] else "✗"
        print(f"  {status} {r['test']} ({r['elapsed']:.1f}s)")

    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
