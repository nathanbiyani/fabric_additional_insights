"""Foundry agent orchestrator — chat completions with tool-calling loop."""

import json
import sys
import traceback
from pathlib import Path

from opentelemetry import trace

from backend.connectors.foundry_client import get_openai_client
from backend.config import FOUNDRY_MODEL
from backend.guardrails.content_safety import ContentSafetyGuard
from backend.tools import query_data_agent, generate_dax, subgroup_comparison

tracer = trace.get_tracer(__name__)

# ---------------------------------------------------------------------------
# Skill / system prompt
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "system_prompt.md"
_SKILL_PATH = Path(__file__).resolve().parent.parent / "skills" / "additional-insights" / "SKILL.md"


def _load_system_prompt() -> str:
    """Load identity prompt + skill body, return the combined system message."""
    # Identity / behavioral layer
    identity = _SYSTEM_PROMPT_PATH.read_text().strip()

    # Domain skill layer (strip YAML front matter)
    raw = _SKILL_PATH.read_text()
    if raw.startswith("---"):
        end = raw.index("---", 3)
        skill_body = raw[end + 3:].strip()
    else:
        skill_body = raw.strip()

    return f"{identity}\n\n{skill_body}"


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------
_TOOLS = {
    "query_data_agent": query_data_agent,
    "generate_dax": generate_dax,
    "run_subgroup_comparison": subgroup_comparison,
}

_TOOL_SCHEMAS = [
    query_data_agent.SCHEMA,
    generate_dax.SCHEMA,
    subgroup_comparison.SCHEMA,
]

MAX_TOOL_ROUNDS = 10  # safety cap to prevent infinite loops


def _log(msg: str, verbose: bool = True) -> None:
    """Print a step-level log line when verbose mode is on."""
    if verbose:
        print(f"\033[90m[agent] {msg}\033[0m", file=sys.stderr, flush=True)


def _execute_tool(name: str, arguments: dict) -> str:
    """Dispatch a tool call and return the result string."""
    module = _TOOLS.get(name)
    if module is None:
        return json.dumps({"error": f"Unknown tool: {name}"})
    with tracer.start_as_current_span(f"tool:{name}") as span:
        span.set_attribute("tool.name", name)
        span.set_attribute("tool.arguments", json.dumps(arguments))
        try:
            result = module.execute(arguments)
            span.set_attribute("tool.result_length", len(result))
            return result
        except Exception as e:
            span.set_attribute("tool.error", str(e))
            return json.dumps({"error": f"{name} failed: {e}", "traceback": traceback.format_exc()})


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
MAX_HISTORY_TURNS = 10  # keep last N user+assistant pairs


def run_streaming(user_message: str, history: list | None = None, verbose: bool = True):
    """Run the agent pipeline, yielding step events as they happen.

    Args:
        user_message: Current user question.
        history: Optional list of prior {"role": ..., "content": ...} dicts.

    Yields dicts:
      {"type": "reasoning", "content": str}
      {"type": "tool_call", "call_id": str, "name": str, "arguments": str}
      {"type": "tool_result", "call_id": str, "output": str}
      {"type": "answer", "content": str}
    """
    with tracer.start_as_current_span("agent:run") as span:
        span.set_attribute("agent.user_message_length", len(user_message))

        # --- Input guardrail ---
        _log("Content safety: checking input...", verbose)
        guard = ContentSafetyGuard()
        safe, details = guard.check(user_message)

        # Jailbreak / prompt injection check (input only)
        jailbreak_safe, jailbreak_details = guard.check_jailbreak(user_message)
        jailbreak_detected = jailbreak_details.get("attackDetected", False)

        # Block if either check fails
        input_safe = safe and jailbreak_safe

        yield {
            "type": "guardrail",
            "stage": "input",
            "passed": input_safe,
            "categories": ["Hate", "SelfHarm", "Sexual", "Violence", "Jailbreak"],
            "threshold": guard._threshold,
            "scores": {**details.get("scores", {}), "Jailbreak": 1 if jailbreak_detected else 0},
            "blocked_category": (
                "Jailbreak" if not jailbreak_safe
                else details.get("category") if not safe
                else None
            ),
        }

        if not input_safe:
            blocked_by = "Jailbreak" if not jailbreak_safe else details.get("category")
            _log(f"Content safety: INPUT BLOCKED ({blocked_by})", verbose)
            yield {"type": "answer", "content": guard.BLOCKED_MESSAGE}
            return
        _log("Content safety: input OK", verbose)

        # --- Build initial messages ---
        system_prompt = _load_system_prompt()
        trimmed_history = (history or [])[-MAX_HISTORY_TURNS * 2:]
        if trimmed_history:
            _log(f"Including {len(trimmed_history)} history messages", verbose)
        messages = [
            {"role": "system", "content": system_prompt},
            *trimmed_history,
            {"role": "user", "content": user_message},
        ]

        client = get_openai_client()
        round_num = 0

        # --- Tool-calling loop ---
        for round_num in range(1, MAX_TOOL_ROUNDS + 1):
            _log(f"Round {round_num}: calling model...", verbose)
            resp = client.chat.completions.create(
                model=FOUNDRY_MODEL,
                messages=messages,
                tools=_TOOL_SCHEMAS,
                max_completion_tokens=4096,
            )

            choice = resp.choices[0]
            _log(f"Round {round_num}: finish_reason={choice.finish_reason}", verbose)

            # If the model produced a final text response, we're done
            if choice.finish_reason == "stop":
                final_text = choice.message.content or ""
                _log("Model produced final response", verbose)
                break

            # Yield reasoning text (emitted alongside tool calls)
            if choice.message.content:
                _log(f"Thinking: {choice.message.content}", verbose)
                yield {"type": "reasoning", "content": choice.message.content}

            # If the model wants to call tools
            if choice.finish_reason == "tool_calls" and choice.message.tool_calls:
                messages.append(choice.message)

                for tool_call in choice.message.tool_calls:
                    fn_name = tool_call.function.name
                    fn_args_str = tool_call.function.arguments

                    _log(f"→ Calling: {fn_name}", verbose)
                    _log(f"  Args: {fn_args_str}", verbose)

                    yield {
                        "type": "tool_call",
                        "call_id": tool_call.id,
                        "name": fn_name,
                        "arguments": fn_args_str,
                    }

                    fn_args = json.loads(fn_args_str)
                    result = _execute_tool(fn_name, fn_args)
                    _log(f"← {fn_name} returned {len(result)} chars", verbose)

                    yield {
                        "type": "tool_result",
                        "call_id": tool_call.id,
                        "output": result,
                    }

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": result,
                    })

                continue

            # Unexpected finish reason
            final_text = choice.message.content or "(No response generated)"
            break
        else:
            final_text = "(Agent exceeded maximum tool-calling rounds)"
            _log("WARN: hit max tool rounds", verbose)

        # --- Output guardrail ---
        _log("Content safety: checking output...", verbose)
        safe_out, details_out = guard.check(final_text)

        yield {
            "type": "guardrail",
            "stage": "output",
            "passed": safe_out,
            "categories": ["Hate", "SelfHarm", "Sexual", "Violence"],
            "threshold": guard._threshold,
            "scores": details_out.get("scores", {}),
            "blocked_category": details_out.get("category") if not safe_out else None,
        }

        if not safe_out:
            _log(f"Content safety: OUTPUT BLOCKED ({details_out.get('category')})", verbose)
            screened_output = (
                "The agent generated a response that was flagged by our "
                "content safety policy. Please try rephrasing your question."
            )
        else:
            _log("Content safety: output OK", verbose)
            screened_output = final_text

        span.set_attribute("agent.tool_rounds", round_num)
        span.set_attribute("agent.output_length", len(screened_output))
        yield {"type": "answer", "content": screened_output}


def run(user_message: str, history: list | None = None, verbose: bool = True) -> str:
    """Run the agent pipeline, return final answer string."""
    result = ""
    for step in run_streaming(user_message, history=history, verbose=verbose):
        if step["type"] == "answer":
            result = step["content"]
    return result
