"""LLM clients used by discovery extractors.

Production extraction uses Claude tool calls, not free-form JSON replies. Tests
and fixture dry-runs use FixtureToolClient so they do not touch the network.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from agents.common.cost import CostMeter

try:
    from src.ai.client import UsageTracker
except ImportError:  # pragma: no cover - fallback only for isolated agent tests
    UsageTracker = None


# Anthropic prompt-caching multipliers on the input rate.
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.10


# What a server-side fallback model costs, USD per million tokens (Anthropic price list,
# 3 Nov 2026): the models Sonnet 5.5 and Opus 5.5 fall back to on a refusal.
FALLBACK_PRICES: dict[str, dict[str, float]] = {
    "claude-sonnet-5": {"input": 2.0, "output": 10.0},
    "claude-opus-5": {"input": 5.0, "output": 25.0},
    "claude-opus-4-8": {"input": 5.0, "output": 25.0},
}


@dataclass
class LLMUsage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    # 14 Dec 2026 (agent optimization 15): calls asked again (the tool was not called)
    # and calls answered by a fallback model, each priced and counted against the
    # ceilings like any other. Thinking tokens are billed as output tokens and are in
    # output_tokens.
    retries: int = 0
    fallbacks: int = 0

    def snapshot(self) -> dict[str, object]:
        cached_total = self.cache_write_tokens + self.cache_read_tokens
        return {
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_hit_rate": (
                round(self.cache_read_tokens / cached_total, 3) if cached_total else 0.0
            ),
            "cost_usd": round(self.cost_usd, 6),
            "retries": self.retries,
            "fallbacks": self.fallbacks,
        }


USAGE_COUNTER_FIELDS = (
    "calls",
    "input_tokens",
    "output_tokens",
    "cache_write_tokens",
    "cache_read_tokens",
)


def llm_usage_snapshot(client) -> dict[str, int]:
    """Return counters from a tool client without assuming it is the production client."""
    usage = getattr(client, "usage", None)
    if usage is None:
        return {field: 0 for field in USAGE_COUNTER_FIELDS}
    return {
        field: int(getattr(usage, field, 0) or 0)
        for field in USAGE_COUNTER_FIELDS
    }


def llm_usage_delta(
    before: dict[str, int],
    after: dict[str, int],
) -> dict[str, int | float]:
    """Compute phase-local usage and a token-weighted prompt-cache hit rate."""
    delta = {
        field: max(0, int(after.get(field, 0)) - int(before.get(field, 0)))
        for field in USAGE_COUNTER_FIELDS
    }
    cache_total = delta["cache_write_tokens"] + delta["cache_read_tokens"]
    return {
        **delta,
        "cache_hit_rate": (
            round(delta["cache_read_tokens"] / cache_total, 3)
            if cache_total
            else 0.0
        ),
    }


def unwrap_tool_input(answer: dict[str, Any], input_schema: Mapping[str, Any]) -> dict[str, Any]:
    """The tool input itself. 4 Dec 2026 test: the model sometimes nests its whole
    answer under one key (often the tool's name, sometimes as a JSON string), so
    every field read as missing. Unwrapped only when that one key is not a field of
    the schema and what it holds carries the schema's fields."""
    fields = set((input_schema or {}).get("properties") or {})
    if len(answer) != 1 or not fields or set(answer) & fields:
        return answer
    inner = next(iter(answer.values()))
    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except ValueError:
            return answer
    if isinstance(inner, Mapping) and set(inner) & fields:
        return dict(inner)
    return answer


# One stalled call held a run for the SDK's own ten minutes, three times over: on a poor
# connection a search of eight minutes took more than half an hour (31 Dec 2026). A call
# that has not answered by then is tried again, then recorded against its page only.
CALL_TIMEOUT_S = 240.0
CONNECT_TIMEOUT_S = 15.0


def claude_client():
    """The Claude service, with a limit on how long one call may hold a run."""
    import httpx
    from anthropic import Anthropic

    return Anthropic(timeout=httpx.Timeout(CALL_TIMEOUT_S, connect=CONNECT_TIMEOUT_S), max_retries=2)


class ClaudeToolClient:
    """Thin Anthropic client wrapper for structured tool output."""

    def __init__(
        self,
        model: str,
        *,
        cost_meter: CostMeter | None = None,
        input_usd_per_million: float = 0.0,
        output_usd_per_million: float = 0.0,
        effort: str | None = None,
        think_first: bool = False,
    ):
        from agents.common.claude_models import current

        # Per role (30 Nov 2026): e.g. triage runs on Haiku 5.5 at medium effort and
        # thinks before it calls its tool.
        self.effort = effort
        self.think_first = think_first

        self.model = current(model)   # an old model name runs on its successor (30 Nov 2026)
        self.cost_meter = cost_meter
        self.input_usd_per_million = float(input_usd_per_million or 0.0)
        self.output_usd_per_million = float(output_usd_per_million or 0.0)
        self.usage = LLMUsage()
        self.usage_tracker = UsageTracker(model=self.model) if UsageTracker is not None else None
        self._client = None

    def _get_client(self):
        if self._client is None:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise RuntimeError("ANTHROPIC_API_KEY is not set")
            self._client = claude_client()
        return self._client

    def extract_with_tool(
        self,
        *,
        system: str,
        user: str,
        tool_name: str,
        tool_description: str,
        input_schema: dict[str, Any],
        max_tokens: int = 2048,
        cached_user: str | None = None,
        cache_prefix: bool = False,
    ) -> dict[str, Any]:
        kwargs = build_messages_create_kwargs(
            model=self.model,
            system=system,
            user=user,
            tool_name=tool_name,
            tool_description=tool_description,
            input_schema=input_schema,
            max_tokens=max_tokens,
            cached_user=cached_user,
            cache_prefix=cache_prefix,
        )
        from agents.common.claude_models import apply_model_rules, called_tool, declined

        kwargs = apply_model_rules(kwargs, effort=self.effort, think_first=self.think_first)
        response = self._get_client().messages.create(**kwargs)
        self._record_usage(response)
        # Sonnet 5.5 and Opus 5.5 (and a think-first role) are asked for the tool in
        # words (they refuse a forced call); if one answers without it, ask once more.
        if (kwargs.get("tool_choice", {}).get("type") == "auto" and not called_tool(response, tool_name)
                and getattr(response, "stop_reason", None) not in ("max_tokens", "refusal")):
            response = self._get_client().messages.create(**kwargs)
            self._record_usage(response, retry=True)
        # Why the model stopped ("end_turn", "tool_use", "max_tokens", "refusal"): lets a
        # caller tell a truncated answer from a malformed or declined one.
        self.last_stop_reason = getattr(response, "stop_reason", None)
        refusal = declined(response)
        if refusal:
            raise RuntimeError(refusal)

        for block in response.content:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == tool_name:
                return unwrap_tool_input(dict(block.input), input_schema)
        raise RuntimeError(f"Claude did not call required tool {tool_name!r}")

    def _record_usage(self, response, *, retry: bool = False) -> None:
        from agents.common.claude_models import price

        usage_obj = getattr(response, "usage", None)
        has_cache_tokens = bool(
            int(getattr(usage_obj, "cache_creation_input_tokens", 0) or 0)
            or int(getattr(usage_obj, "cache_read_input_tokens", 0) or 0)
        )
        answered = getattr(response, "model", None)
        # The answering model's own name, not its successor's: a fallback to an older model
        # is exactly a model that ``current`` would map back to this one.
        fallback = (isinstance(answered, str) and bool(answered)
                    and not answered.startswith(self.model))
        if retry:
            self.usage.retries += 1
        if fallback:
            self.usage.fallbacks += 1
        label = f"claude:{answered if fallback else self.model}" + (
            ":retry" if retry else "") + (":fallback" if fallback else "")
        # UsageTracker predates prompt caching and does not price cached tokens,
        # so fall through to the manual path whenever caching is in play (and for a
        # fallback model, priced at its own rates).
        if self.usage_tracker is not None and not has_cache_tokens and not fallback:
            before_cost = self.usage_tracker.cost_estimate()
            self.usage_tracker.record(response)
            after_cost = self.usage_tracker.cost_estimate()
            self.usage.calls = self.usage_tracker.calls
            self.usage.input_tokens = self.usage_tracker.input_tokens
            self.usage.output_tokens = self.usage_tracker.output_tokens
            self.usage.cost_usd = after_cost
            if self.cost_meter is not None:
                self.cost_meter.add(after_cost - before_cost, label=label)
            return

        usage = getattr(response, "usage", None)
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        cache_write = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        cache_read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        rates = {}
        if fallback:
            from agents.common.claude_models import PRICES

            own = PRICES.get(answered) or FALLBACK_PRICES.get(answered)
            rates = ({"input": own["input"], "output": own["output"]} if own
                     else price(answered, input_tokens + cache_write + cache_read))
        in_rate = rates.get("input", self.input_usd_per_million)
        out_rate = rates.get("output", self.output_usd_per_million)
        cost = (
            input_tokens * in_rate
            + cache_write * in_rate * CACHE_WRITE_MULTIPLIER
            + cache_read * in_rate * CACHE_READ_MULTIPLIER
            + output_tokens * out_rate
        ) / 1_000_000
        self.usage.calls += 1
        self.usage.input_tokens += input_tokens
        self.usage.output_tokens += output_tokens
        self.usage.cache_write_tokens += cache_write
        self.usage.cache_read_tokens += cache_read
        self.usage.cost_usd += cost
        if self.cost_meter is not None:
            self.cost_meter.add(cost, label=label)


class BatchPending(RuntimeError):
    """A batch client's request is queued; its answer comes after ``run_pending``."""


class BatchToolClient(ClaudeToolClient):
    """``ClaudeToolClient`` through the Message Batches API, at half the price (30 Nov 2026).

    For one-off scripts nobody waits for. ``plan_with_batch`` runs the script's loop
    twice: the first pass queues every request (each call raises ``BatchPending``, which
    the scripts already treat as one organization left unclassified), the whole set is
    sent as one batch, and the second pass reads each answer. No server-side fallback:
    the Batches API rejects it.
    """

    BATCH_DISCOUNT = 0.5

    def __init__(self, model: str, *, cost_meter: CostMeter | None = None,
                 input_usd_per_million: float = 0.0, output_usd_per_million: float = 0.0,
                 effort: str | None = None, think_first: bool = False,
                 max_usd: float | None = None, poll_seconds: float = 30.0, sleep=None):
        super().__init__(model, cost_meter=cost_meter,
                         input_usd_per_million=input_usd_per_million * self.BATCH_DISCOUNT,
                         output_usd_per_million=output_usd_per_million * self.BATCH_DISCOUNT,
                         effort=effort, think_first=think_first)
        self.usage_tracker = None   # it prices at the standard rate; batches cost half
        self.max_usd = max_usd
        self.poll_seconds = poll_seconds
        self._sleep = sleep
        self.pending: dict[str, dict[str, Any]] = {}
        self.results: dict[str, dict[str, Any] | str] = {}
        self.tools: dict[str, str] = {}

    @staticmethod
    def _key(request: dict[str, Any]) -> str:
        import hashlib

        return "r" + hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:40]

    def extract_with_tool(self, *, system: str, user: str, tool_name: str, tool_description: str,
                          input_schema: dict[str, Any], max_tokens: int = 2048,
                          cached_user: str | None = None, cache_prefix: bool = False) -> dict[str, Any]:
        from agents.common.claude_models import apply_model_rules

        request = apply_model_rules(build_messages_create_kwargs(
            model=self.model, system=system, user=user, tool_name=tool_name,
            tool_description=tool_description, input_schema=input_schema, max_tokens=max_tokens,
            cached_user=cached_user, cache_prefix=cache_prefix),
            effort=self.effort, think_first=self.think_first, fallback=False)
        key = self._key(request)
        if key in self.results:
            answer = self.results[key]
            if isinstance(answer, str):
                raise RuntimeError(answer)
            return dict(answer)
        self.pending[key] = request
        self.tools[key] = tool_name
        raise BatchPending(key)

    def estimated_usd(self) -> float:
        """A worst case for the queued requests: every character a token, every output token used."""
        chars = sum(len(json.dumps(r, default=str)) for r in self.pending.values())
        output = sum(int(r.get("max_tokens") or 0) for r in self.pending.values())
        return (chars * self.input_usd_per_million + output * self.output_usd_per_million) / 1_000_000

    def run_pending(self) -> int:
        """Send the queued requests as one batch, wait for it, and keep each answer."""
        import time

        from agents.common.claude_models import declined

        if not self.pending:
            return 0
        if self.max_usd is not None and self.usage.cost_usd + self.estimated_usd() > self.max_usd:
            raise RuntimeError(f"the batch could cost up to ${self.estimated_usd():.2f}, over the "
                               f"${self.max_usd:.2f} cap; raise --max-usd or use --limit")
        client = self._get_client()
        batch = client.messages.batches.create(requests=[
            {"custom_id": key, "params": request} for key, request in self.pending.items()])
        sleep = self._sleep or time.sleep
        while client.messages.batches.retrieve(batch.id).processing_status != "ended":
            sleep(self.poll_seconds)
        for entry in client.messages.batches.results(batch.id):
            key = entry.custom_id
            if entry.result.type != "succeeded":
                self.results[key] = f"batch request {entry.result.type}"
                continue
            message = entry.result.message
            self._record_usage(message)
            refusal = declined(message)
            tool = next((b for b in message.content if getattr(b, "type", None) == "tool_use"
                         and getattr(b, "name", None) == self.tools.get(key)), None)
            self.results[key] = refusal or (dict(tool.input) if tool is not None
                                            else f"Claude did not call required tool {self.tools.get(key)!r}")
        sent = len(self.pending)
        self.pending.clear()
        return sent


def plan_with_batch(build, client: BatchToolClient):
    """Run ``build(client)`` once to queue the requests, send them as one batch, run it again."""
    build(client)
    client.run_pending()
    return build(client)


class BatchPending(RuntimeError):
    """A batch client's request is queued; its answer comes after ``run_pending``."""


class BatchToolClient(ClaudeToolClient):
    """``ClaudeToolClient`` through the Message Batches API, at half the price (30 Nov 2026).

    For one-off scripts nobody waits for. ``plan_with_batch`` runs the script's loop
    twice: the first pass queues every request (each call raises ``BatchPending``, which
    the scripts already treat as one organization left unclassified), the whole set is
    sent as one batch, and the second pass reads each answer. No server-side fallback:
    the Batches API rejects it.
    """

    BATCH_DISCOUNT = 0.5

    def __init__(self, model: str, *, cost_meter: CostMeter | None = None,
                 input_usd_per_million: float = 0.0, output_usd_per_million: float = 0.0,
                 effort: str | None = None, think_first: bool = False,
                 max_usd: float | None = None, poll_seconds: float = 30.0, sleep=None):
        super().__init__(model, cost_meter=cost_meter,
                         input_usd_per_million=input_usd_per_million * self.BATCH_DISCOUNT,
                         output_usd_per_million=output_usd_per_million * self.BATCH_DISCOUNT,
                         effort=effort, think_first=think_first)
        self.usage_tracker = None   # it prices at the standard rate; batches cost half
        self.max_usd = max_usd
        self.poll_seconds = poll_seconds
        self._sleep = sleep
        self.pending: dict[str, dict[str, Any]] = {}
        self.results: dict[str, dict[str, Any] | str] = {}
        self.tools: dict[str, str] = {}

    @staticmethod
    def _key(request: dict[str, Any]) -> str:
        import hashlib

        return "r" + hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:40]

    def extract_with_tool(self, *, system: str, user: str, tool_name: str, tool_description: str,
                          input_schema: dict[str, Any], max_tokens: int = 2048,
                          cached_user: str | None = None, cache_prefix: bool = False) -> dict[str, Any]:
        from agents.common.claude_models import apply_model_rules

        request = apply_model_rules(build_messages_create_kwargs(
            model=self.model, system=system, user=user, tool_name=tool_name,
            tool_description=tool_description, input_schema=input_schema, max_tokens=max_tokens,
            cached_user=cached_user, cache_prefix=cache_prefix),
            effort=self.effort, think_first=self.think_first, fallback=False)
        key = self._key(request)
        if key in self.results:
            answer = self.results[key]
            if isinstance(answer, str):
                raise RuntimeError(answer)
            return dict(answer)
        self.pending[key] = request
        self.tools[key] = tool_name
        raise BatchPending(key)

    def estimated_usd(self) -> float:
        """A worst case for the queued requests: every character a token, every output token used."""
        chars = sum(len(json.dumps(r, default=str)) for r in self.pending.values())
        output = sum(int(r.get("max_tokens") or 0) for r in self.pending.values())
        return (chars * self.input_usd_per_million + output * self.output_usd_per_million) / 1_000_000

    def run_pending(self) -> int:
        """Send the queued requests as one batch, wait for it, and keep each answer."""
        import time

        from agents.common.claude_models import declined

        if not self.pending:
            return 0
        if self.max_usd is not None and self.usage.cost_usd + self.estimated_usd() > self.max_usd:
            raise RuntimeError(f"the batch could cost up to ${self.estimated_usd():.2f}, over the "
                               f"${self.max_usd:.2f} cap; raise --max-usd or use --limit")
        client = self._get_client()
        batch = client.messages.batches.create(requests=[
            {"custom_id": key, "params": request} for key, request in self.pending.items()])
        sleep = self._sleep or time.sleep
        while client.messages.batches.retrieve(batch.id).processing_status != "ended":
            sleep(self.poll_seconds)
        for entry in client.messages.batches.results(batch.id):
            key = entry.custom_id
            if entry.result.type != "succeeded":
                self.results[key] = f"batch request {entry.result.type}"
                continue
            message = entry.result.message
            self._record_usage(message)
            refusal = declined(message)
            tool = next((b for b in message.content if getattr(b, "type", None) == "tool_use"
                         and getattr(b, "name", None) == self.tools.get(key)), None)
            self.results[key] = refusal or (dict(tool.input) if tool is not None
                                            else f"Claude did not call required tool {self.tools.get(key)!r}")
        sent = len(self.pending)
        self.pending.clear()
        return sent


def plan_with_batch(build, client: BatchToolClient):
    """Run ``build(client)`` once to queue the requests, send them as one batch, run it again."""
    build(client)
    client.run_pending()
    return build(client)


class FixtureToolClient:
    """Deterministic tool client for tests and offline fixture runs."""

    def __init__(self, payload: dict[str, Any]):
        self.payload = payload
        self.usage = LLMUsage()

    @classmethod
    def from_path(cls, path: Path) -> FixtureToolClient:
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def extract_with_tool(self, **_: Any) -> dict[str, Any]:
        self.usage.calls += 1
        return copy.deepcopy(self.payload)


def _background_cached(system: str):
    """The system prompt as two blocks, the background marked for reuse; as it was when
    it has no background."""
    from agents.common import um6p_profile

    head, sep, rest = system.partition("\n\n" + um6p_profile.CONTEXT_END)
    if not sep or not system.startswith(um6p_profile.CONTEXT_HEADER):
        return system
    own = rest.lstrip("\n")
    blocks = [{"type": "text", "text": head + "\n\n" + um6p_profile.CONTEXT_END,
               "cache_control": {"type": "ephemeral"}}]
    return blocks + ([{"type": "text", "text": own}] if own else [])


def build_messages_create_kwargs(
    *,
    model: str,
    system: str,
    user: str,
    tool_name: str,
    tool_description: str,
    input_schema: dict[str, Any],
    max_tokens: int = 2048,
    cached_user: str | None = None,
    cache_prefix: bool = False,
) -> dict[str, Any]:
    """Build the Anthropic Messages.create request for tool-schema extraction.

    When ``cached_user`` is supplied the request is split so the stable prefix --
    system prompt, tool schema, and shared context -- is marked for prompt
    caching, and only ``user`` varies between calls. Cache reads are billed at a
    tenth of the input rate, which is the dominant cost saving on batched triage
    where the shared prefix is most of every request.
    """
    # 18 Dec 2026: every agent's call starts with the UM6P / OCP background and the line
    # on how its kind of task uses it (agents/common/um6p_profile). It sits in the system
    # prompt, the part of the call that is reused (cached) between calls.
    from agents.common import um6p_profile

    system = um6p_profile.with_context(system, um6p_profile.role_for(tool_name))
    cache_marker = {"type": "ephemeral"}
    tool: dict[str, Any] = {
        "name": tool_name,
        "description": tool_description,
        "input_schema": input_schema,
    }

    if cached_user is None and cache_prefix:
        # Only the system prompt and the tool are shared between calls (the Light
        # Pull: the same boxes for every organisation of a category, 6 Nov 2026).
        tool["cache_control"] = cache_marker
        return {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": cache_marker}],
            "messages": [{"role": "user", "content": user}],
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": tool_name},
        }
    if cached_user is None:
        # The background is the same for every call of an agent: marked for reuse, so a
        # repeated call (one per candidate, one per organisation) pays a tenth for it.
        return {
            "model": model,
            "max_tokens": max_tokens,
            "system": _background_cached(system),
            "messages": [{"role": "user", "content": user}],
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": tool_name},
        }

    tool["cache_control"] = cache_marker
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": [
            {"type": "text", "text": system, "cache_control": cache_marker}
        ],
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": cached_user,
                        "cache_control": cache_marker,
                    },
                    {"type": "text", "text": user},
                ],
            }
        ],
        "tools": [tool],
        "tool_choice": {"type": "tool", "name": tool_name},
    }
