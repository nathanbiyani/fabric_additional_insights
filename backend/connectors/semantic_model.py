"""Run DAX queries against a Power BI semantic model."""

import json
import logging
import urllib.request
import urllib.error

from azure.identity import DefaultAzureCredential

from backend.config import POWERBI_API_SCOPE, POWERBI_API_URL

_credential = DefaultAzureCredential()
logger = logging.getLogger(__name__)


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
    try:
        resp = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        error_body = e.read().decode()[:1000]
        logger.error("Power BI executeQueries failed: HTTP %s — %s", e.code, error_body)
        raise RuntimeError(f"Power BI API error {e.code}: {error_body}") from e
    data = json.loads(resp.read())
    return data["results"][0]["tables"][0]["rows"]
