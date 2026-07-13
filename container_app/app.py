"""Container App bridge — exposes backend tools as REST endpoints for Copilot Studio.

Authenticates to Fabric/Foundry/Power BI via managed identity (same tenant as
the resources). Copilot Studio in a different tenant calls these endpoints with
an API key in the x-api-key header.

Endpoints:
  POST /api/query           — query Fabric Data Agent (natural language → answer)
  POST /api/generate-dax    — translate question → DAX + parsed intent
  POST /api/subgroup        — run subgroup comparison / outlier detection
  POST /api/ask             — full orchestrated flow (all three tools)
  GET  /health              — liveness probe
"""

import hmac
import json
import logging
import os

from dotenv import load_dotenv

load_dotenv(override=False)

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.tools import generate_dax, query_data_agent, subgroup_comparison

app = FastAPI(
    title="Additional Insights API",
    version="1.0.0",
    description="Cross-tenant bridge for the Additional Insights analytics agent.",
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class QuestionRequest(BaseModel):
    question: str = Field(..., description="Natural-language business question")


class SubgroupRequest(BaseModel):
    generate_dax_result: dict = Field(..., description="Output from /api/generate-dax")
    comparison_dimensions: list[str] = Field(
        ..., description="2-3 orthogonal dimension columns to compare against"
    )


# ---------------------------------------------------------------------------
# Auth helper — constant-time API key check
# ---------------------------------------------------------------------------
def _check_api_key(provided: str | None) -> None:
    expected = os.environ.get("API_KEY", "")
    if not expected:
        logger.error("API_KEY not configured — all requests will be rejected")
        raise HTTPException(status_code=401, detail="API key not configured")
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


# ---------------------------------------------------------------------------
# Health probe (no auth)
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# POST /api/query — Fabric Data Agent natural-language Q&A
# ---------------------------------------------------------------------------
@app.post("/api/query")
def api_query(body: QuestionRequest, x_api_key: str | None = Header(None)):
    _check_api_key(x_api_key)
    try:
        result = query_data_agent.execute({"question": body.question})
        return {"answer": result}
    except Exception as e:
        logger.exception("query_data_agent failed")
        return JSONResponse({"error": str(e)}, status_code=500)


# ---------------------------------------------------------------------------
# POST /api/generate-dax — DAX generation + intent parsing
# ---------------------------------------------------------------------------
@app.post("/api/generate-dax")
def api_generate_dax(body: QuestionRequest, x_api_key: str | None = Header(None)):
    _check_api_key(x_api_key)
    try:
        result = generate_dax.execute({"question": body.question})
        return JSONResponse(content=json.loads(result))
    except Exception as e:
        logger.exception("generate_dax failed")
        return JSONResponse({"error": str(e)}, status_code=500)


# ---------------------------------------------------------------------------
# POST /api/subgroup — Subgroup comparison / outlier detection
# ---------------------------------------------------------------------------
@app.post("/api/subgroup")
def api_subgroup(body: SubgroupRequest, x_api_key: str | None = Header(None)):
    _check_api_key(x_api_key)
    try:
        args = {
            "generate_dax_result": json.dumps(body.generate_dax_result),
            "comparison_dimensions": body.comparison_dimensions,
        }
        result = subgroup_comparison.execute(args)
        return JSONResponse(content=json.loads(result))
    except Exception as e:
        logger.exception("subgroup_comparison failed")
        return JSONResponse({"error": str(e)}, status_code=500)


# ---------------------------------------------------------------------------
# POST /api/ask — Full orchestrated agent flow
# ---------------------------------------------------------------------------
@app.post("/api/ask")
def api_ask(body: QuestionRequest, x_api_key: str | None = Header(None)):
    _check_api_key(x_api_key)

    result = {}

    # Step 1: Query Fabric Data Agent
    try:
        result["data_answer"] = query_data_agent.execute({"question": body.question})
    except Exception as e:
        logger.exception("Step 1 (query) failed")
        result["data_answer"] = f"Error: {e}"

    # Step 2: Generate DAX to parse intent
    try:
        dax_raw = generate_dax.execute({"question": body.question})
        dax_result = json.loads(dax_raw)
        result["dax_result"] = dax_result
    except Exception as e:
        logger.exception("Step 2 (generate_dax) failed")
        result["dax_result"] = {"error": str(e)}
        return JSONResponse(content=result)

    # Step 3: Subgroup comparison with auto-selected dimensions
    try:
        comparison_dims = _pick_comparison_dims(dax_result)
        if comparison_dims:
            outlier_raw = subgroup_comparison.execute({
                "generate_dax_result": json.dumps(dax_result),
                "comparison_dimensions": comparison_dims,
            })
            result["outliers"] = json.loads(outlier_raw)
            result["comparison_dimensions_used"] = comparison_dims
        else:
            result["outliers"] = []
            result["comparison_dimensions_used"] = []
    except Exception as e:
        logger.exception("Step 3 (subgroup) failed")
        result["outliers"] = {"error": str(e)}

    return result


def _pick_comparison_dims(dax_result: dict) -> list[str]:
    """Auto-select 2-3 orthogonal comparison dimensions, excluding primary + filters."""
    from backend.connectors.schema_cache import get_column_cardinality, get_dax_to_short

    primary = dax_result.get("primary_dimension", "")
    filters = set(dax_result.get("filters", {}).keys())
    exclude = {primary} | filters

    mapping = get_dax_to_short()
    seen = set()
    candidates = []
    for short in mapping.values():
        if short in seen or short in exclude:
            continue
        seen.add(short)
        card = get_column_cardinality(short)
        if card is not None and 2 <= card <= 50:
            candidates.append((short, card))

    candidates.sort(key=lambda x: (0 if 5 <= x[1] <= 20 else 1, x[1]))

    selected = []
    tables_used = set()
    for col, _ in candidates:
        table = col.split("[")[0] if "[" in col else ""
        if table not in tables_used or len(tables_used) >= 3:
            selected.append(col)
            tables_used.add(table)
        if len(selected) >= 3:
            break

    return selected
