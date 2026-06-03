"""Inspect the most recent agent trace from Application Insights."""

import json
import os
import subprocess
import urllib.parse
import urllib.request

APP_INSIGHTS_ID = os.environ.get("APP_INSIGHTS_ID", "")

def get_token():
    result = subprocess.run(
        ["az", "account", "get-access-token", "--resource",
         "https://api.applicationinsights.io", "--query", "accessToken", "-o", "tsv"],
        capture_output=True, text=True
    )
    return result.stdout.strip()

def query_ai(token, q):
    base = f"https://api.applicationinsights.io/v1/apps/{APP_INSIGHTS_ID}/query"
    body = json.dumps({"query": q}).encode()
    req = urllib.request.Request(
        base, data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        resp = urllib.request.urlopen(req)
        return json.loads(resp.read())
    except urllib.request.HTTPError as e:
        print(f"HTTP {e.code}: {e.read().decode()[:500]}")
        raise

def main():
    token = get_token()

    # 1. Get the most recent agent:run operation_Id
    r = query_ai(token, 'dependencies | where timestamp > ago(30m) and name == "agent:run" | top 1 by timestamp desc | project operation_Id')
    op_id = r["tables"][0]["rows"][0][0]
    print(f"=== Trace ID: {op_id} ===\n")

    # 2. Get all spans in this trace
    r2 = query_ai(token, f'dependencies | where operation_Id == "{op_id}" | project timestamp, id, name, duration, type, resultCode, success, customDimensions | order by timestamp asc')

    rows = r2["tables"][0]["rows"]
    print(f"Total spans: {len(rows)}\n")

    for row in rows:
        ts = row[0]
        span_id = row[1]
        name = row[2]
        dur = row[3]
        typ = row[4]
        result_code = row[5]
        success = row[6]
        custom = row[7] if row[7] else "{}"
        if isinstance(custom, str):
            custom = json.loads(custom)

        dur_str = f"{dur:.0f}ms" if dur < 1000 else f"{dur/1000:.1f}s"

        print(f"[{dur_str:>8}] {name}")
        print(f"           type={typ}  success={success}  resultCode={result_code}")

        # Show interesting attributes
        for k, v in sorted(custom.items()):
            if any(x in k for x in ["gen_ai", "tool.", "agent.", "server.address", "http.request.method"]):
                val = str(v)[:300]
                print(f"           {k}: {val}")

        print()

    # 3. Also check the requests table for the parent request
    print("--- Requests (top-level) ---")
    r3 = query_ai(token, f'requests | where operation_Id == "{op_id}" | project timestamp, name, duration, resultCode, customDimensions | order by timestamp asc')
    for row in r3["tables"][0]["rows"]:
        print(f"  [{row[2]:.0f}ms] {row[1]} (code={row[3]})")
        cd = json.loads(row[4]) if isinstance(row[4], str) else (row[4] or {})
        for k, v in sorted(cd.items()):
            if any(x in k for x in ["gen_ai", "agent"]):
                print(f"           {k}: {str(v)[:200]}")

if __name__ == "__main__":
    main()
