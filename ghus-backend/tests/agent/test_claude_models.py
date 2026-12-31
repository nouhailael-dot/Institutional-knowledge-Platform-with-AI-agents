"""The current Claude models and what each needs in a request (30 Nov 2026)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.common import claude_models as cm
from agents.common.llm import ClaudeToolClient

ROOT = Path(__file__).resolve().parents[2]


def _forced(model, max_tokens=2048, system="Read the page."):
    return {"model": model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": '{"page": "x"}'}],
            "tools": [{"name": "submit"}], "tool_choice": {"type": "tool", "name": "submit"}}


def test_old_names_run_on_their_successors():
    assert cm.current("claude-haiku-4-5") == cm.HAIKU == "claude-haiku-5-5"
    assert cm.current("claude-haiku-4-5-20251001") == cm.HAIKU
    assert cm.current("claude-sonnet-5") == cm.SONNET == "claude-sonnet-5-5"
    assert cm.current("claude-opus-4-8") == cm.OPUS == "claude-opus-5-5"
    assert cm.current("claude-sonnet-5-5") == cm.SONNET


def test_sonnet_and_opus_are_asked_for_the_tool_in_words_with_room_and_fallback():
    for old in ("claude-sonnet-5", "claude-opus-4-8"):
        request = cm.apply_model_rules(_forced(old))
        assert request["model"] == cm.current(old)
        assert request["tool_choice"] == {"type": "auto"}
        assert request["system"].endswith("Answer by calling the submit tool.")
        assert request["messages"][0]["content"] == '{"page": "x"}'   # the message is untouched
        assert request["output_config"] == {"effort": "medium"}
        assert request["max_tokens"] == 2048 + cm.THINKING_ROOM["medium"]
        assert request["extra_body"] == {"fallbacks": "default"}
        assert cm.FALLBACK_BETA in request["extra_headers"]["anthropic-beta"]


def test_a_cached_system_prompt_keeps_its_cached_block_first():
    cached = [{"type": "text", "text": "Rules", "cache_control": {"type": "ephemeral"}}]
    request = cm.apply_model_rules(_forced("claude-sonnet-5-5", system=cached))
    assert request["system"][0] == cached[0]
    assert request["system"][-1] == {"type": "text", "text": "Answer by calling the submit tool."}


def test_haiku_keeps_its_forced_call_and_needs_no_room_or_fallback():
    request = cm.apply_model_rules(_forced("claude-haiku-4-5-20251001", max_tokens=700))
    assert request["model"] == cm.HAIKU
    assert request["tool_choice"] == {"type": "tool", "name": "submit"}
    assert request["max_tokens"] == 700
    assert request["output_config"] == {"effort": "low"}
    assert "extra_body" not in request and "extra_headers" not in request


def test_a_plain_haiku_request_gets_room_to_think():
    request = cm.apply_model_rules({"model": cm.HAIKU, "max_tokens": 256, "messages": []})
    assert request["max_tokens"] == 256 + cm.THINKING_ROOM["low"]


def test_effort_can_be_set_by_the_caller_or_a_setting(monkeypatch):
    assert cm.apply_model_rules({"model": cm.OPUS, "max_tokens": 10, "messages": []},
                                effort="low")["output_config"]["effort"] == "low"
    keep = cm.apply_model_rules({"model": cm.SONNET, "max_tokens": 10, "messages": [],
                                 "output_config": {"effort": "high"}})
    assert keep["output_config"]["effort"] == "high"
    monkeypatch.setenv("GHUS_EFFORT_SONNET", "high")
    assert cm.effort_for("claude-sonnet-5") == "high"
    monkeypatch.setenv("GHUS_EFFORT_SONNET", "nonsense")
    assert cm.effort_for(cm.SONNET) == "medium"


def test_non_streaming_requests_stay_under_the_sdk_timeout_but_streaming_does_not():
    assert cm.apply_model_rules({"model": cm.SONNET, "max_tokens": 16000, "messages": []})["max_tokens"] \
        == cm.NON_STREAMING_MAX
    assert cm.apply_model_rules({"model": cm.OPUS, "max_tokens": 16000, "messages": []},
                                streaming=True)["max_tokens"] == 16000 + cm.THINKING_ROOM["medium"]


def test_no_fallback_when_the_caller_says_so():
    request = cm.apply_model_rules(_forced(cm.SONNET), fallback=False)
    assert "extra_body" not in request


def test_haiku_long_prompts_use_the_second_rate_card():
    assert cm.price(cm.HAIKU, 1000) == {"input": 0.10, "output": 0.50}
    assert cm.price(cm.HAIKU, 150_000) == {"input": 0.50, "output": 2.50}
    assert cm.price("claude-opus-4-8") == {"input": 4.0, "output": 20.0}


def test_a_declined_request_reads_as_one_sentence():
    refused = SimpleNamespace(stop_reason="refusal", stop_details=SimpleNamespace(category="cyber"))
    assert cm.declined(refused) == "Claude declined this request (cyber); try rewording it."
    assert cm.declined(SimpleNamespace(stop_reason="end_turn")) is None


class _Client:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def _reply(content, stop="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop,
                           usage=SimpleNamespace(input_tokens=10, output_tokens=5))


def test_the_shared_helper_asks_once_more_when_sonnet_skips_the_tool():
    tool = SimpleNamespace(type="tool_use", name="submit", input={"ok": True})
    client = ClaudeToolClient("claude-sonnet-5")
    client._client = _Client([_reply([SimpleNamespace(type="text", text="Here")]), _reply([tool], "tool_use")])
    assert client.extract_with_tool(system="s", user="u", tool_name="submit", tool_description="d",
                                    input_schema={"type": "object"}) == {"ok": True}
    assert len(client._client.calls) == 2
    assert client._client.calls[0]["tool_choice"] == {"type": "auto"}


def test_the_shared_helper_reports_a_declined_request():
    client = ClaudeToolClient(cm.OPUS)
    client._client = _Client([_reply([], "refusal")])
    with pytest.raises(RuntimeError, match="Claude declined this request"):
        client.extract_with_tool(system="s", user="u", tool_name="submit", tool_description="d",
                                 input_schema={"type": "object"})
    assert len(client._client.calls) == 1


def test_the_platform_copy_is_the_same_module():
    agents = (ROOT / "agents/common/claude_models.py").read_text(encoding="utf-8")
    platform = (ROOT.parent / "src/claude_models.py").read_text(encoding="utf-8")
    body = lambda text: text[text.index("Moved from Claude Haiku 4.5"):]
    assert body(agents) == body(platform)


def test_a_think_first_haiku_role_asks_for_its_tool_in_words():
    request = cm.apply_model_rules(_forced(cm.HAIKU), effort="medium", think_first=True)
    assert request["tool_choice"] == {"type": "auto"}
    assert request["system"].endswith("Answer by calling the submit tool.")
    assert request["max_tokens"] == 2048 + cm.THINKING_ROOM["medium"]
    assert "extra_body" not in request   # Haiku 5.5 has no server-side fallback


def test_triage_runs_on_haiku_at_medium_effort_and_thinks_first():
    from agents.common.config import load_sources_config
    from agents.common.cost import CostMeter
    from agents.discovery.search import run as search_run

    config = dict(load_sources_config(ROOT)["open_web_discovery"])
    client = search_run._build_llm_client(config, CostMeter(max_usd=1))
    assert (client.model, client.effort, client.think_first) == (cm.HAIKU, "medium", True)
    assert client.input_usd_per_million == 0.1 and client.output_usd_per_million == 0.5


class _Batches:
    def __init__(self, replies):
        self.replies, self.created, self.polls = replies, None, 0

    def create(self, requests):
        self.created = requests
        return SimpleNamespace(id="batch_1")

    def retrieve(self, batch_id):
        self.polls += 1
        return SimpleNamespace(processing_status="ended" if self.polls > 1 else "in_progress")

    def results(self, batch_id):
        for item in self.created:
            yield SimpleNamespace(custom_id=item["custom_id"], result=SimpleNamespace(
                type="succeeded", message=self.replies(item["params"])))


def test_a_batch_queues_the_requests_then_answers_them_at_half_price():
    from agents.common.llm import BatchToolClient, plan_with_batch

    def reply(params):
        org = params["messages"][0]["content"]
        return SimpleNamespace(stop_reason="tool_use", usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
                               content=[SimpleNamespace(type="tool_use", name="submit", input={"org": org})])

    batches = _Batches(reply)
    client = BatchToolClient(cm.HAIKU, input_usd_per_million=0.1, output_usd_per_million=0.5,
                             max_usd=1.0, sleep=lambda _s: None)
    client._client = SimpleNamespace(messages=SimpleNamespace(batches=batches))

    def build(c):
        out = {}
        for org in ("A", "B"):
            try:
                out[org] = c.extract_with_tool(system="s", user=org, tool_name="submit",
                                               tool_description="d", input_schema={"type": "object"})
            except Exception as exc:  # noqa: BLE001 - as the scripts do
                out[org] = type(exc).__name__
        return out

    assert plan_with_batch(build, client) == {"A": {"org": "A"}, "B": {"org": "B"}}
    assert len(batches.created) == 2 and "extra_body" not in batches.created[0]["params"]
    assert client.usage.cost_usd == pytest.approx(2 * (1000 * 0.05 + 100 * 0.25) / 1_000_000)


def test_a_batch_over_the_spending_cap_is_not_sent():
    from agents.common.llm import BatchPending, BatchToolClient

    client = BatchToolClient(cm.SONNET, input_usd_per_million=2.0, output_usd_per_million=10.0, max_usd=0.000001)
    with pytest.raises(BatchPending):
        client.extract_with_tool(system="s", user="u", tool_name="t", tool_description="d",
                                 input_schema={"type": "object"})
    with pytest.raises(RuntimeError, match="over the"):
        client.run_pending()


def test_one_stalled_call_never_holds_a_run_for_long(monkeypatch):
    """31 Dec 2026: the SDK waits ten minutes a call, three times over."""
    import anthropic

    from agents.common import llm
    from agents.discovery.search import providers

    made = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **options: made.append(options) or object())
    llm.ClaudeToolClient("claude-haiku-5-5")._get_client()
    provider = object.__new__(providers.ClaudeWebSearchProvider)
    provider.client = None
    provider._client()
    assert len(made) == 2 and all(o["max_retries"] == 2 for o in made)
    assert all((o["timeout"].read, o["timeout"].connect) == (240.0, 15.0) for o in made)
