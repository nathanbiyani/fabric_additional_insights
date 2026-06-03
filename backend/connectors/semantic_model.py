"""Run DAX queries against a Power BI semantic model."""

import json
import urllib.request

from azure.identity import DefaultAzureCredential

from backend.config import POWERBI_API_SCOPE, POWERBI_API_URL

_credential = DefaultAzureCredential()


def run_dax(query: str) -> list[dict]:
    """Execute a DAX query and return the result rows."""
    token = _credential.get_token(POWERBI_API_SCOPE).token
    body = json.dumps(
        {
            "queries": [{"query": query}],
            "serializerSettings": {"includeNulls": True},
        }
    ).encode()
    req = urllib.request.Request(
        POWERBI_API_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    resp = urllib.request.urlopen(req)
    data = json.loads(resp.read())
    return data["results"][0]["tables"][0]["rows"]
