"""Authentication helpers for Fabric and Foundry."""

from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient

from backend.config import FABRIC_API_SCOPE, FOUNDRY_ENDPOINT

_credential = DefaultAzureCredential()


def get_fabric_token() -> str:
    """Get a Fabric API token via DefaultAzureCredential."""
    return _credential.get_token(FABRIC_API_SCOPE).token


def get_foundry_project_client() -> AIProjectClient:
    """Return an AIProjectClient for the Foundry project."""
    return AIProjectClient(
        credential=DefaultAzureCredential(),
        endpoint=FOUNDRY_ENDPOINT,
    )
