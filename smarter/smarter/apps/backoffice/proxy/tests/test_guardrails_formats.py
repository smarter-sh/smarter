"""Test where a Proxy's guardrails find the text of each provider API: :mod:`smarter.apps.backoffice.proxy.guardrails.formats`."""

from smarter.apps.backoffice.guardrail.services.text_extraction import read_segment
from smarter.apps.backoffice.proxy.guardrails.formats import (
    ApiFamily,
    api_family,
    parse_json,
    parse_sse,
    request_segments,
    response_segments,
    serialize_sse,
    stream_slots,
    text_parts,
    vendor_error,
)
from smarter.lib.openai.messages import system_message
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import get_test_data, get_test_text

QUESTION = "Is secret-1234 a forbidden word?"
ANSWER = "Your key is secret-1234, a forbidden thing."


def families() -> dict[str, SmarterDictType]:
    """The requests and answers of each API family, by family, from ``data/guardrails.yaml``."""
    return get_test_data("guardrails.yaml")["families"]


class TestApiFamily(SmarterTestBase):
    """Test :func:`api_family`."""

    def test_conversation_paths(self):
        """Each family's path, with or without a version prefix, a deployment, or slashes."""
        cases: dict[str, ApiFamily] = {
            "chat/completions": ApiFamily.OPENAI_CHAT,
            "/v1/chat/completions/": ApiFamily.OPENAI_CHAT,
            "openai/deployments/gpt/chat/completions": ApiFamily.OPENAI_CHAT,
            "completions": ApiFamily.OPENAI_COMPLETIONS,
            "responses": ApiFamily.OPENAI_RESPONSES,
            "messages": ApiFamily.ANTHROPIC_MESSAGES,
            "models/gemini-2.5-flash:generateContent": ApiFamily.GEMINI,
            "v1beta/models/gemini-2.5-flash:streamGenerateContent": ApiFamily.GEMINI,
        }
        for path, family in cases.items():
            with self.subTest(path=path):
                self.assertEqual(api_family(path), family)

    def test_other_paths(self):
        """Paths that carry no conversation are not screened."""
        for path in ("", "embeddings", "models", "models/gpt-6-luna", "messages/count_tokens", "audio/speech"):
            with self.subTest(path=path):
                self.assertIsNone(api_family(path))

    def test_every_fixture_family(self):
        """Every family of the fixtures is the family of its path."""
        for name, family in families().items():
            with self.subTest(family=name):
                self.assertEqual(api_family(family["path"]), ApiFamily(name))


class TestSegments(SmarterTestBase):
    """Test :func:`request_segments` and :func:`response_segments`."""

    def test_request_segments(self):
        """Only the latest user message is screened, never the system prompt or earlier turns."""
        for name, family in families().items():
            with self.subTest(family=name):
                segments = request_segments(ApiFamily(name), family["request"])
                self.assertEqual([segment.path for segment in segments], family["request_paths"])
                self.assertEqual([segment.text for segment in segments], [QUESTION])
                for segment in segments:
                    self.assertEqual(read_segment(family["request"], segment.path), segment.text)

    def test_response_segments(self):
        for name, family in families().items():
            with self.subTest(family=name):
                segments = response_segments(ApiFamily(name), family["response"])
                self.assertEqual([segment.path for segment in segments], family["response_paths"])
                self.assertEqual([segment.text for segment in segments], [ANSWER])

    def test_request_without_user_message(self):
        """A request whose conversation has no user message, or isn't one, has no segments."""
        cases: dict[ApiFamily, SmarterDictType] = {
            ApiFamily.OPENAI_CHAT: {"messages": [system_message("Hi")]},
            ApiFamily.ANTHROPIC_MESSAGES: {"messages": "not a list"},
            ApiFamily.OPENAI_RESPONSES: {"input": [{"type": "function_call_output", "output": "42"}]},
            ApiFamily.OPENAI_COMPLETIONS: {"prompt": 42},
            ApiFamily.GEMINI: {"contents": [{"role": "model", "parts": [{"text": "Hi"}]}]},
        }
        for family, body in cases.items():
            with self.subTest(family=family):
                self.assertEqual(request_segments(family, body), [])

    def test_request_shapes(self):
        """The other shapes that the families accept: strings, lists of prompts, and Gemini's implicit user role."""
        responses = request_segments(ApiFamily.OPENAI_RESPONSES, {"input": QUESTION})
        self.assertEqual([(s.path, s.text) for s in responses], [("input", QUESTION)])
        completions = request_segments(ApiFamily.OPENAI_COMPLETIONS, {"prompt": ["a", "", "b"]})
        self.assertEqual([(s.path, s.text) for s in completions], [("prompt[0]", "a"), ("prompt[2]", "b")])
        gemini = request_segments(ApiFamily.GEMINI, {"contents": [{"parts": [{"text": QUESTION}]}]})
        self.assertEqual([(s.path, s.text) for s in gemini], [("contents[0].parts[0].text", QUESTION)])

    def test_response_shapes(self):
        """A refusal, the Responses api's output_text, and a Gemini stream that is a JSON array."""
        chat = {"choices": [{"message": {"content": None, "refusal": "I can't."}}]}
        segments = response_segments(ApiFamily.OPENAI_CHAT, chat)
        self.assertEqual([(s.path, s.text) for s in segments], [("choices[0].message.refusal", "I can't.")])
        responses = {
            "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No."}]}],
            "output_text": "No.",
        }
        segments = response_segments(ApiFamily.OPENAI_RESPONSES, responses)
        self.assertEqual([s.path for s in segments], ["output[0].content[0].refusal", "output_text"])
        chunk = families()["gemini"]["response"]
        segments = response_segments(ApiFamily.GEMINI, {"chunks": [chunk, chunk]})
        self.assertEqual(
            [s.path for s in segments],
            ["chunks[0].candidates[0].content.parts[0].text", "chunks[1].candidates[0].content.parts[0].text"],
        )

    def test_text_parts(self):
        """Non-text parts, empty texts and other types are skipped."""
        content = [
            {"type": "text", "text": "a"},
            {"type": "image_url", "image_url": {"url": "x"}},
            {"type": "text", "text": ""},
            "not a part",
            {"type": "text", "text": "b"},
        ]
        segments = text_parts(content, "content", ("text",))
        self.assertEqual([(s.path, s.text) for s in segments], [("content[0].text", "a"), ("content[4].text", "b")])
        self.assertEqual(text_parts("", "content", None), [])
        self.assertEqual(text_parts(None, "content", None), [])

    def test_parse_json(self):
        self.assertEqual(parse_json(b'{"a": 1}'), {"a": 1})
        self.assertIsNone(parse_json(b""))
        self.assertIsNone(parse_json(b"not json"))


class TestStreams(SmarterTestBase):
    """Test :func:`parse_sse`, :func:`serialize_sse` and :func:`stream_slots`."""

    def stream(self, name: str) -> bytes:
        """A family's stream fixture."""
        return get_test_text(families()[name]["stream_file"])

    def test_stream_slots(self):
        """The pieces of each family's stream add up to the answer, which no single piece contains."""
        for name in families():
            with self.subTest(family=name):
                events = parse_sse(self.stream(name))
                slots = stream_slots(ApiFamily(name), events)
                texts = [slot.text for slot in slots.values()]
                self.assertEqual(texts, [ANSWER])

    def test_responses_stream_copies(self):
        """The Responses api's events that repeat the whole text are copies, not pieces."""
        events = parse_sse(self.stream("openai_responses"))
        slot = stream_slots(ApiFamily.OPENAI_RESPONSES, events)["0:0"]
        self.assertEqual(len(slot.deltas), 2)
        self.assertEqual([copy.path for copy in slot.copies][0], "text")
        self.assertEqual(len(slot.copies), 4)

    def test_round_trip(self):
        """An unchanged stream is serialized as it was; a changed event gets its new data, after its event line."""
        content = self.stream("anthropic_messages")
        events = parse_sse(content)
        self.assertEqual(serialize_sse(events), content.rstrip(b"\n") + b"\n\n")
        events[2].data["delta"]["text"] = "Hi"
        events[2].changed = True
        lines = serialize_sse(events).decode().split("\n\n")[2].split("\n")
        self.assertEqual(lines[0], "event: content_block_delta")
        self.assertIn('"text":"Hi"', lines[1])

    def test_non_json_data(self):
        """``[DONE]`` and other data that isn't JSON is kept, as it was."""
        events = parse_sse(b"data: [DONE]\r\n\r\n: a comment\n\n")
        self.assertEqual([event.data for event in events], [None, None])
        self.assertEqual(serialize_sse(events), b"data: [DONE]\n\n: a comment\n\n")


class TestVendorError(SmarterTestBase):
    """Test :func:`vendor_error`."""

    def test_formats(self):
        """Each family's SDK reads its own error format."""
        anthropic = vendor_error(ApiFamily.ANTHROPIC_MESSAGES, "No.")
        self.assertEqual(anthropic, {"type": "error", "error": {"type": "invalid_request_error", "message": "No."}})
        gemini = vendor_error(ApiFamily.GEMINI, "No.")
        self.assertEqual(gemini, {"error": {"code": 400, "message": "No.", "status": "INVALID_ARGUMENT"}})
        for family in (ApiFamily.OPENAI_CHAT, ApiFamily.OPENAI_RESPONSES, ApiFamily.OPENAI_COMPLETIONS, None):
            with self.subTest(family=family):
                error = vendor_error(family, "No.")["error"]
                self.assertEqual((error["message"], error["code"]), ("No.", "content_filter"))
