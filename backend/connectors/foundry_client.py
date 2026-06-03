"""Foundry OpenAI client via AIProjectClient."""

from openai import AzureOpenAI

from backend.connectors.auth import get_foundry_project_client
from backend.config import FOUNDRY_MODEL


def get_openai_client() -> AzureOpenAI:
    """Return an OpenAI client configured for the Foundry project."""
    project = get_foundry_project_client()
    return project.get_openai_client()


def chat(messages: list[dict], model: str = FOUNDRY_MODEL) -> str:
    """Send a chat completion request and return the response text."""
    client = get_openai_client()
    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        max_completion_tokens=4096,
    )
    return resp.choices[0].message.content or ""
