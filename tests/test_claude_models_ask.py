"""Ask Compass on the current models (30 Nov 2026): Opus 5.5 answers, Haiku 5.5 condenses."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src import claude_models as cm
from src import generate


class _Stream:
    def __init__(self, texts, final):
        self.text_stream, self._final = iter(texts), final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._final


class _Client:
    def __init__(self, stream=None, create=None):
        self.kwargs, self._stream, self._create = [], stream, create
        self.messages = self

    def stream(self, **kwargs):
        self.kwargs.append(kwargs)
        return self._stream

    def create(self, **kwargs):
        self.kwargs.append(kwargs)
        return self._create


class AskModelTests(unittest.TestCase):
    def test_the_answer_runs_on_opus_5_5_with_room_effort_and_fallback(self):
        final = SimpleNamespace(stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1))
        client = _Client(stream=_Stream(["The answer."], final))
        with patch.object(generate, "_get_client", return_value=client):
            text = "".join(generate.stream_answer("Who works on water?", []))
        self.assertEqual(text, "The answer.")
        sent = client.kwargs[0]
        self.assertEqual(sent["model"], cm.OPUS)
        self.assertEqual(sent["output_config"], {"effort": "medium"})
        self.assertEqual(sent["max_tokens"], generate.MAX_TOKENS + cm.THINKING_ROOM["medium"])
        self.assertEqual(sent["extra_body"], {"fallbacks": "default"})

    def test_a_declined_question_reads_as_one_sentence(self):
        final = SimpleNamespace(stop_reason="refusal", stop_details=SimpleNamespace(category="bio"),
                                usage=SimpleNamespace(input_tokens=1, output_tokens=0))
        client = _Client(stream=_Stream([], final))
        with patch.object(generate, "_get_client", return_value=client):
            text = "".join(generate.stream_answer("Something declined", []))
        self.assertEqual(text, "Claude declined this request (bio); try rewording it.")

    def test_condensing_runs_on_haiku_5_5_at_low_effort(self):
        reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="Standalone?")])
        client = _Client(create=reply)
        with patch.object(generate, "_get_client", return_value=client):
            out = generate.condense_question([{"q": "Water labs?", "a": "Three."}], "And in Texas?")
        self.assertEqual(out, "Standalone?")
        self.assertEqual(client.kwargs[0]["model"], cm.HAIKU)
        self.assertEqual(client.kwargs[0]["output_config"], {"effort": "low"})
        self.assertNotIn("extra_body", client.kwargs[0])


class AskSqlModelTests(unittest.TestCase):
    def test_the_sql_plan_stays_on_opus_and_the_result_is_phrased_on_haiku(self):
        from src import router

        reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="12 labs.")])
        client = _Client(create=reply)
        with patch.object(router, "_get_client", return_value=client):
            router.plan("How many labs in Texas?")
            text = router.format_sql_answer("How many labs in Texas?", "SELECT 1", ["n"], [(12,)])
        self.assertEqual(text, "12 labs.")
        plan_call, phrase_call = client.kwargs
        self.assertEqual((plan_call["model"], plan_call["output_config"]["effort"]), (cm.OPUS, "medium"))
        self.assertEqual((phrase_call["model"], phrase_call["output_config"]["effort"]), (cm.HAIKU, "low"))


if __name__ == "__main__":
    unittest.main()
