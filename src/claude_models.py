"""The Claude models Compass uses, and what each needs in a request (30 Nov 2026).

Platform copy of ghus-backend/agents/common/claude_models.py (the platform and the agents run
as separate programs); keep the two the same.

Moved from Claude Haiku 4.5, Claude Sonnet 5 and Claude Opus 4.8 to Claude Haiku 5.5,
Claude Sonnet 5.5 and Claude Opus 5.5. What changes in a request, applied by
``apply_model_rules`` wherever a request is built:

* Effort is set explicitly. The newer models think by default (Opus 5.5 always does),
  and effort is what controls how much: ``low`` for Haiku's quick steps, ``medium`` for
  Sonnet's extraction and Opus's answers. Each can be changed for testing with
  GHUS_EFFORT_HAIKU / GHUS_EFFORT_SONNET / GHUS_EFFORT_OPUS (low, medium, high, xhigh, max).
* Sonnet 5.5 and Opus 5.5 refuse a forced tool call (``tool_choice`` "tool" or "any").
  The request asks for the tool in words instead (``auto``), and the caller checks that
  the tool was called. Haiku 5.5 still accepts a forced call (and then skips thinking).
* Thinking counts toward ``max_tokens``, so a request that will think gets room for it.
* A request Sonnet 5.5 or Opus 5.5 declines (``stop_reason`` "refusal") is retried by the
  API on the model Anthropic recommends (server-side fallback). Haiku 5.5 has none.

Older model names are mapped to the new ones, so a setting or a stored value that still
says ``claude-haiku-4-5`` runs on Haiku 5.5.
"""

from __future__ import annotations

import os
from typing import Any

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"
OPUS = "claude-opus-5-5"

OLD_TO_NEW = {
    "claude-haiku-4-5": HAIKU,
    "claude-haiku-4-5-20251001": HAIKU,
    "claude-sonnet-5": SONNET,
    "claude-opus-4-8": OPUS,
}

# USD per million tokens (standard API). Haiku 5.5 has a second, higher rate card for
# prompts over 100K tokens.
PRICES: dict[str, dict[str, float]] = {
    HAIKU: {"input": 0.10, "output": 0.50, "long_input": 0.50, "long_output": 2.50, "long_above": 100_000},
    SONNET: {"input": 2.0, "output": 10.0},
    OPUS: {"input": 4.0, "output": 20.0},
}

DEFAULT_EFFORT = {HAIKU: "low", SONNET: "medium", OPUS: "medium"}
_EFFORT_SETTING = {HAIKU: "GHUS_EFFORT_HAIKU", SONNET: "GHUS_EFFORT_SONNET", OPUS: "GHUS_EFFORT_OPUS"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")

NO_FORCED_TOOL = frozenset({SONNET, OPUS})
SERVER_FALLBACK = frozenset({SONNET, OPUS})
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Room for thinking on top of the answer, by effort level.
THINKING_ROOM = {"low": 2048, "medium": 6144, "high": 12288, "xhigh": 24576, "max": 32768}
# Above this a non-streaming request risks the SDK's ten-minute timeout.
NON_STREAMING_MAX = 21000


def current(model: str) -> str:
    """The model to call: an old name maps to its successor."""
    return OLD_TO_NEW.get(str(model), str(model))


def effort_for(model: str) -> str:
    model = current(model)
    chosen = os.environ.get(_EFFORT_SETTING.get(model, ""), "").strip().lower()
    return chosen if chosen in EFFORTS else DEFAULT_EFFORT.get(model, "medium")


def price(model: str, prompt_tokens: int = 0) -> dict[str, float]:
    """Input and output USD per million tokens for this model and prompt size."""
    rate = PRICES.get(current(model))
    if not rate:
        return {}
    if rate.get("long_above") and prompt_tokens > rate["long_above"]:
        return {"input": rate["long_input"], "output": rate["long_output"]}
    return {"input": rate["input"], "output": rate["output"]}


def _add_to_system(system: Any, text: str) -> Any:
    """Add a sentence at the end of the system prompt, after any cached part.

    The user's message is left exactly as the caller built it (some are JSON)."""
    if not system:
        return text
    if isinstance(system, str):
        return f"{system}\n\n{text}"
    return [*list(system), {"type": "text", "text": text}]


def apply_model_rules(kwargs: dict[str, Any], *, effort: str | None = None,
                      fallback: bool = True, streaming: bool = False,
                      think_first: bool = False) -> dict[str, Any]:
    """The request ready for the current model (see the module notes). Returns a copy.

    ``think_first``: on Haiku 5.5 too, ask for the tool in words rather than forcing it,
    so the model thinks (at the chosen effort) before it calls the tool; a forced call
    skips thinking."""
    request = dict(kwargs)
    model = request["model"] = current(request["model"])
    if model not in DEFAULT_EFFORT:
        return request
    output_config = dict(request.get("output_config") or {})
    if effort in EFFORTS:
        output_config["effort"] = effort
    output_config.setdefault("effort", effort_for(model))
    request["output_config"] = output_config

    thinks = True
    choice = request.get("tool_choice") or {}
    if choice.get("type") in ("tool", "any"):
        if model in NO_FORCED_TOOL or think_first:
            name = choice.get("name")
            request["tool_choice"] = {"type": "auto"}
            request["system"] = _add_to_system(
                request.get("system"),
                f"Answer by calling the {name} tool." if name else "Answer by calling one of the tools.")
        else:
            thinks = False   # Haiku 5.5 answers a forced call without thinking
    if thinks and isinstance(request.get("max_tokens"), int):
        wanted = request["max_tokens"] + THINKING_ROOM.get(output_config["effort"], 6144)
        request["max_tokens"] = wanted if streaming else min(wanted, max(NON_STREAMING_MAX, request["max_tokens"]))

    if fallback and model in SERVER_FALLBACK:
        headers = dict(request.get("extra_headers") or {})
        betas = [b for b in str(headers.get("anthropic-beta", "")).split(",") if b.strip()]
        if FALLBACK_BETA not in betas:
            betas.append(FALLBACK_BETA)
        headers["anthropic-beta"] = ",".join(betas)
        request["extra_headers"] = headers
        request["extra_body"] = {**dict(request.get("extra_body") or {}), "fallbacks": "default"}
    return request


def tell_usage(on_usage: Any, model: str, response: Any) -> None:
    """Give one call's token usage to ``on_usage(model, usage)``, when somebody counts it.
    Recording usage never breaks an answer."""
    usage = getattr(response, "usage", None)
    if on_usage is None or usage is None:
        return
    try:
        on_usage(model, usage)
    except Exception:  # noqa: BLE001
        pass


def declined(response: Any) -> str | None:
    """A plain sentence when Claude declined the request, else None."""
    if getattr(response, "stop_reason", None) != "refusal":
        return None
    details = getattr(response, "stop_details", None)
    category = getattr(details, "category", None) if details is not None else None
    return ("Claude declined this request" + (f" ({category})" if category else "")
            + "; try rewording it.")


def called_tool(response: Any, name: str | None = None) -> bool:
    return any(getattr(b, "type", None) == "tool_use" and (name is None or getattr(b, "name", None) == name)
               for b in getattr(response, "content", None) or [])
