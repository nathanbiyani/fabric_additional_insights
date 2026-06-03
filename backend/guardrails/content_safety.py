"""Input/output guardrails using Azure AI Content Safety."""

import json
import logging

from azure.core.rest import HttpRequest
from azure.identity import DefaultAzureCredential
from azure.ai.contentsafety import ContentSafetyClient
from azure.ai.contentsafety.models import AnalyzeTextOptions

from backend.config import CONTENT_SAFETY_ENDPOINT, CONTENT_SAFETY_THRESHOLD

logger = logging.getLogger(__name__)


class ContentSafetyGuard:
    """Screens text for harmful content before/after agent processing."""

    BLOCKED_MESSAGE = (
        "Your request was blocked by our content safety policy. "
        "Please rephrase your question to focus on business data analysis."
    )

    def __init__(self):
        self._client = ContentSafetyClient(
            CONTENT_SAFETY_ENDPOINT,
            DefaultAzureCredential(),
        )
        self._threshold = CONTENT_SAFETY_THRESHOLD

    def check(self, text: str) -> tuple[bool, dict]:
        """Analyze text for harmful content.

        Returns (is_safe, details). details always contains category_scores
        and, if blocked, the triggering category/severity.
        """
        response = self._client.analyze_text(AnalyzeTextOptions(text=text))
        scores = {str(item.category): item.severity for item in response.categories_analysis}
        for item in response.categories_analysis:
            if item.severity >= self._threshold:
                return False, {
                    "category": str(item.category),
                    "severity": item.severity,
                    "scores": scores,
                }
        return True, {"scores": scores}

    def check_jailbreak(self, user_prompt: str) -> tuple[bool, dict]:
        """Screen user input for jailbreak / prompt injection via Prompt Shield.

        Returns (is_safe, details) where details contains 'attackDetected' bool.
        """
        try:
            request = HttpRequest(
                method="POST",
                url=f"{CONTENT_SAFETY_ENDPOINT}/contentsafety/text:shieldPrompt?api-version=2024-09-01",
                json={"userPrompt": user_prompt, "documents": []},
                headers={"Content-Type": "application/json"},
            )
            response = self._client.send_request(request)
            response.raise_for_status()
            body = response.json()
            attack = body.get("userPromptAnalysis", {}).get("attackDetected", False)
            return not attack, {"attackDetected": attack}
        except Exception as e:
            logger.warning("Prompt Shield call failed, allowing request: %s", e)
            return True, {"attackDetected": False, "error": str(e)}

    def check_input(self, user_message: str) -> tuple[bool, str]:
        """Screen user input. Returns (is_safe, message_to_use).

        If blocked, message_to_use is the refusal message.
        If safe, message_to_use is the original input unchanged.
        """
        safe, details = self.check(user_message)
        if not safe:
            return False, self.BLOCKED_MESSAGE
        return True, user_message

    def check_output(self, agent_response: str) -> tuple[bool, str]:
        """Screen agent output. Returns (is_safe, message_to_return).

        If blocked, message_to_return is a safe fallback.
        If safe, message_to_return is the original response unchanged.
        """
        safe, details = self.check(agent_response)
        if not safe:
            return False, (
                "The agent generated a response that was flagged by our "
                "content safety policy. Please try rephrasing your question."
            )
        return True, agent_response
