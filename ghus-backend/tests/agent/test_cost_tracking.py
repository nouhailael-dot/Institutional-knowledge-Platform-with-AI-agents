"""Retries and fallback answers are priced and counted (14 Dec 2026, optimization 15)."""

from types import SimpleNamespace

from agents.common.cost import CostMeter
from agents.common.llm import ClaudeToolClient


def _response(model, *, tool=True):
    content = [SimpleNamespace(type="tool_use", name="answer", input={"ok": True})] if tool else [
        SimpleNamespace(type="text", text="I will answer.")]
    return SimpleNamespace(model=model, content=content, stop_reason="tool_use" if tool else "end_turn",
                           usage=SimpleNamespace(input_tokens=1000, output_tokens=500,
                                                 cache_creation_input_tokens=1,
                                                 cache_read_input_tokens=0))


def _client(responses):
    meter = CostMeter()
    client = ClaudeToolClient(model="claude-sonnet-5-5", cost_meter=meter,
                              input_usd_per_million=2.0, output_usd_per_million=10.0)
    queue = list(responses)
    client._get_client = lambda: SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kw: queue.pop(0)))
    return client, meter


def test_a_second_ask_is_counted_and_labelled_as_a_retry():
    client, meter = _client([_response("claude-sonnet-5-5", tool=False),
                             _response("claude-sonnet-5-5")])
    assert client.extract_with_tool(system="s", user="u", tool_name="answer",
                                    tool_description="d", input_schema={"type": "object"})
    assert client.usage.calls == 2 and client.usage.retries == 1
    assert [e.label for e in meter.entries] == ["claude:claude-sonnet-5-5",
                                                "claude:claude-sonnet-5-5:retry"]


def test_a_fallback_answer_is_priced_at_its_own_model_and_counted():
    client, meter = _client([_response("claude-sonnet-5")])
    client.extract_with_tool(system="s", user="u", tool_name="answer", tool_description="d",
                             input_schema={"type": "object"})
    assert client.usage.fallbacks == 1
    assert meter.entries[0].label == "claude:claude-sonnet-5:fallback"
    assert meter.spent_usd > 0


def test_an_older_fallback_model_is_priced_at_its_own_higher_rate():
    client, meter = _client([_response("claude-opus-4-8")])
    client.model = "claude-opus-5-5"
    client.extract_with_tool(system="s", user="u", tool_name="answer", tool_description="d",
                             input_schema={"type": "object"})
    # 1,000 in + 1 cache write at $5, 500 out at $25 per million.
    assert abs(meter.spent_usd - (1000 * 5 + 1 * 5 * 1.25 + 500 * 25) / 1e6) < 1e-9
