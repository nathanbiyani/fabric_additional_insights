"""Settings loaded from .env file."""

from dotenv import load_dotenv
import os

load_dotenv()

# ── Fabric Data Agent ────────────────────────────────────────────────
FABRIC_WORKSPACE_ID = os.environ.get("FABRIC_WORKSPACE_ID", "")
FABRIC_AGENT_ID = os.environ.get("FABRIC_AGENT_ID", "")
FABRIC_API_VERSION = os.environ.get("FABRIC_API_VERSION", "")

FABRIC_API_SCOPE = "https://api.fabric.microsoft.com/.default"
FABRIC_MCP_URL = (
    f"https://api.fabric.microsoft.com/v1/mcp"
    f"/workspaces/{FABRIC_WORKSPACE_ID}"
    f"/dataagents/{FABRIC_AGENT_ID}"
    f"/agent"
)

# ── Foundry / Azure OpenAI ───────────────────────────────────────────
FOUNDRY_TENANT_ID = os.environ.get("FOUNDRY_TENANT_ID", "")
FOUNDRY_ENDPOINT = os.environ.get(
    "FOUNDRY_PROJECT_ENDPOINT",  # platform-injected in hosted containers
    os.environ.get("FOUNDRY_ENDPOINT", ""),  # local dev fallback
)
FOUNDRY_MODEL = os.environ.get(
    "AZURE_AI_MODEL_DEPLOYMENT_NAME",  # hosted container convention
    os.environ.get("FOUNDRY_MODEL", ""),  # local dev fallback
)
FOUNDRY_API_VERSION = os.environ.get("FOUNDRY_API_VERSION", "")

# ── Power BI / Semantic Model ─────────────────────────────────────────
POWERBI_API_SCOPE = "https://analysis.windows.net/powerbi/api/.default"
SEMANTIC_MODEL_ID = os.environ.get("SEMANTIC_MODEL_ID", "")
DATA_AGENT_TOOL_NAME = os.environ.get("DATA_AGENT_TOOL_NAME", "")
POWERBI_API_URL = (
    f"https://api.powerbi.com/v1.0/myorg/groups/{FABRIC_WORKSPACE_ID}"
    f"/datasets/{SEMANTIC_MODEL_ID}/executeQueries"
)

# ── Content Safety ───────────────────────────────────────────────────
CONTENT_SAFETY_ENDPOINT = os.environ.get("CONTENT_SAFETY_ENDPOINT", "")
CONTENT_SAFETY_THRESHOLD = int(os.environ.get("CONTENT_SAFETY_THRESHOLD", "4"))
