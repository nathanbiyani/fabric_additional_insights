"""Foundry hosted agent entry point — Responses protocol adapter.

Wraps the existing agent orchestrator (backend.agent.run) behind the
ResponsesAgentServerHost so it can be deployed as a Foundry hosted agent.

Required environment variables (platform-injected in hosted containers):
    FOUNDRY_PROJECT_ENDPOINT: Foundry project endpoint
    AZURE_AI_MODEL_DEPLOYMENT_NAME: Model deployment name

Additional env vars (set in agent.yaml environment_variables):
    FABRIC_WORKSPACE_ID, FABRIC_AGENT_ID, FABRIC_API_VERSION,
    SEMANTIC_MODEL_ID, CONTENT_SAFETY_ENDPOINT
"""

import asyncio
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

load_dotenv(override=False)  # local .env; hosted containers inject vars directly

# Note: ResponsesAgentServerHost sets up OTel + Azure Monitor automatically.
# GenAI tracing requires AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING=true (env var).

# Suppress harmless A365 exporter 403 noise (requires admin-provisioned SP).
# Azure Monitor export is unaffected and continues sending traces to App Insights.
logging.getLogger("microsoft.opentelemetry.a365").setLevel(logging.CRITICAL)

from azure.ai.agentserver.responses import (
    CreateResponse,
    ResponseContext,
    ResponseEventStream,
    ResponsesAgentServerHost,
    ResponsesServerOptions,
)

from backend.agent import run_streaming

logger = logging.getLogger(__name__)

pool = ThreadPoolExecutor(max_workers=4)

app = ResponsesAgentServerHost(
    options=ResponsesServerOptions(default_fetch_history_count=1),
)


@app.response_handler
async def handler(
    request: CreateResponse,
    context: ResponseContext,
    _cancellation_signal: asyncio.Event,
):
    """Stream reasoning, tool calls, and final answer as SSE events."""
    user_input = await context.get_input_text() or ""
    logger.info("Processing request %s", context.response_id)

    # Extract conversation history from multi-turn input array
    history = []
    raw_input = getattr(request, "input", None)
    if isinstance(raw_input, list) and len(raw_input) > 1:
        for item in raw_input[:-1]:  # everything before the last user message
            role = item.get("role") if isinstance(item, dict) else getattr(item, "role", None)
            content = item.get("content") if isinstance(item, dict) else getattr(item, "content", None)
            if role in ("user", "assistant") and content:
                history.append({"role": role, "content": str(content)})

    stream = ResponseEventStream(
        response_id=context.response_id,
        request=request,
    )

    yield stream.emit_created()
    yield stream.emit_in_progress()

    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def _agent_thread():
        try:
            for step in run_streaming(user_input, history=history, verbose=True):
                loop.call_soon_threadsafe(queue.put_nowait, step)
        except Exception as exc:
            logger.exception("Agent error for request %s", context.response_id)
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"type": "answer", "content": f"Internal error: {exc}"},
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    loop.run_in_executor(pool, _agent_thread)

    while True:
        step = await queue.get()
        if step is None:
            break

        step_type = step["type"]

        if step_type == "reasoning":
            for event in stream.output_item_reasoning_item(step["content"]):
                yield event

        elif step_type == "guardrail":
            stage = step["stage"]
            call_id = f"guardrail_{stage}"
            for event in stream.output_item_function_call(
                name=f"content_safety_{stage}",
                call_id=call_id,
                arguments=json.dumps({
                    "categories": step["categories"],
                    "threshold": step["threshold"],
                }),
            ):
                yield event
            status = "passed" if step["passed"] else "blocked"
            result = {"status": status, "scores": step.get("scores", {})}
            if step.get("blocked_category"):
                result["blocked_category"] = step["blocked_category"]
            for event in stream.output_item_function_call_output(
                call_id=call_id,
                output=json.dumps(result),
            ):
                yield event

        elif step_type == "tool_call":
            for event in stream.output_item_function_call(
                name=step["name"],
                call_id=step["call_id"],
                arguments=step["arguments"],
            ):
                yield event

        elif step_type == "tool_result":
            for event in stream.output_item_function_call_output(
                call_id=step["call_id"],
                output=step["output"],
            ):
                yield event

        elif step_type == "answer":
            for event in stream.output_item_message(step["content"]):
                yield event

    yield stream.emit_completed()


app.run()
