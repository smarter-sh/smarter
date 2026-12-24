"""
Test :mod:`smarter.apps.backoffice.guardrail.services.text_extraction`.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from openai.types.chat import (
    ChatCompletionContentPartImageParam,
)
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_content_part_image_param import ImageURL

from smarter.apps.backoffice.guardrail.services.payloads import (
    completion_payload,
    messages_payload,
    tool_message_payload,
)
from smarter.apps.backoffice.guardrail.services.text_extraction import (
    extract_segments,
    latest_user_message_index,
    read_segment,
    resolve_path,
    tokenize,
    write_segment,
)
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailStage,
)
from smarter.lib.openai.messages import (
    assistant_message,
    reply_message,
    system_message,
    text_part,
    tool_message,
    user_message,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import input_messages, output_completion


class TestTextExtraction(SmarterTestBase):
    """Test the extraction, reading and writing of the text that guardrails scan."""

    def test_pre_scans_only_the_latest_user_message(self):
        """Test that input guardrails scan the latest user message, not the system prompt nor the history."""
        messages = input_messages(
            "the new message",
            history=[
                user_message("an old message"),
                assistant_message("a reply"),
            ],
        )
        messages.append(assistant_message("a later reply"))
        segments = extract_segments(messages_payload(messages), GuardrailStage.PRE)
        self.assertEqual([(s.path, s.text) for s in segments], [("[3].content", "the new message")])

    def test_tool_scans_the_content(self):
        """Test that tool guardrails scan a tool result's content."""
        segments = extract_segments(tool_message_payload(tool_message("a tool's result")), GuardrailStage.TOOL)
        self.assertEqual([(s.path, s.text) for s in segments], [("content", "a tool's result")])
        self.assertEqual(extract_segments(tool_message_payload(tool_message("")), GuardrailStage.TOOL), [])

    def test_definition_scans_titles_and_descriptions(self):
        """Test that definition guardrails scan a tool's title and description, and those of its input schema."""
        definition = {
            "name": "search",
            "title": "Search",
            "description": "Search the web.",
            "inputSchema": {
                "type": "object",
                "description": "The arguments.",
                "properties": {
                    "query": {"type": "string", "description": "What to search for."},
                    "title": {"type": "string", "title": "A property named title"},
                    "a.b": {"type": "string", "description": "skipped: its path would not resolve"},
                    "options": {"anyOf": [{"description": "First."}, {"type": "null", "description": ""}]},
                },
            },
        }
        segments = extract_segments(definition, GuardrailStage.DEFINITION)
        self.assertEqual(
            [(s.path, s.text) for s in segments],
            [
                ("title", "Search"),
                ("description", "Search the web."),
                ("inputSchema.description", "The arguments."),
                ("inputSchema.properties.query.description", "What to search for."),
                ("inputSchema.properties.title.title", "A property named title"),
                ("inputSchema.properties.options.anyOf[0].description", "First."),
            ],
        )
        for segment in segments:
            self.assertEqual(read_segment(definition, segment.path), segment.text)
        redacted = write_segment(definition, "inputSchema.properties.query.description", "[REDACTED]")
        self.assertEqual(redacted["inputSchema"]["properties"]["query"]["description"], "[REDACTED]")

    def test_arguments_scan_every_string(self):
        """Test that arguments guardrails scan each string in a tool call's arguments, at any depth."""
        arguments = {
            "query": "orders",
            "limit": 5,
            "exact": True,
            "empty": "",
            "a.b": "skipped: its path would not resolve",
            "filters": [{"city": "Vancouver"}, "open", None],
            "range": {"from": "2026-01-01"},
        }
        segments = extract_segments(arguments, GuardrailStage.ARGUMENTS)
        self.assertEqual(
            [(s.path, s.text) for s in segments],
            [
                ("query", "orders"),
                ("filters[0].city", "Vancouver"),
                ("filters[1]", "open"),
                ("range.from", "2026-01-01"),
            ],
        )
        for segment in segments:
            self.assertEqual(read_segment(arguments, segment.path), segment.text)
        redacted = write_segment(arguments, "filters[0].city", "[REDACTED]")
        self.assertEqual(redacted["filters"][0]["city"], "[REDACTED]")
        self.assertEqual(extract_segments([], GuardrailStage.ARGUMENTS), [])

    def test_definition_scans_instructions(self):
        segments = extract_segments({"instructions": "Be brief."}, GuardrailStage.DEFINITION)
        self.assertEqual([(s.path, s.text) for s in segments], [("instructions", "Be brief.")])
        self.assertEqual(extract_segments([], GuardrailStage.DEFINITION), [])
        self.assertEqual(extract_segments({"name": "x", "inputSchema": "not a schema"}, GuardrailStage.DEFINITION), [])

    def test_pre_without_user_message(self):
        """Test a request without a user message."""
        system = system_message("x")
        self.assertEqual(extract_segments(messages_payload([system]), GuardrailStage.PRE), [])
        self.assertEqual(extract_segments([], GuardrailStage.PRE), [])
        self.assertIsNone(latest_user_message_index([]))

    def test_payload_of_another_stage(self):
        """Test that a payload of the wrong shape for its stage has nothing to scan."""
        self.assertEqual(extract_segments({}, GuardrailStage.PRE), [])
        self.assertEqual(extract_segments([], GuardrailStage.POST), [])
        self.assertEqual(extract_segments([], GuardrailStage.TOOL), [])

    def test_pre_content_parts(self):
        """Test that the text parts of a multi-part message are scanned."""
        image = ChatCompletionContentPartImageParam(
            type="image_url", image_url=ImageURL(url="https://example.com/a.png")
        )
        message = user_message([text_part("look at this"), image, text_part("and this")])
        segments = extract_segments(messages_payload([message]), GuardrailStage.PRE)
        self.assertEqual([s.path for s in segments], ["[0].content[0].text", "[0].content[2].text"])

    def test_post(self):
        """Test that output guardrails scan each choice's content, and refusal."""
        completion = output_completion("a reply")
        refused = reply_message(refusal="no")
        completion.choices.append(Choice(index=1, finish_reason="stop", message=refused))
        segments = extract_segments(completion_payload(completion), GuardrailStage.POST)
        self.assertEqual(
            [(s.path, s.text) for s in segments],
            [("choices[0].message.content", "a reply"), ("choices[1].message.refusal", "no")],
        )

    def test_read_and_write(self):
        """Test that write_segment returns a changed copy, and leaves the original unchanged."""
        payload = messages_payload(input_messages("secret"))
        updated = write_segment(payload, "[1].content", "[REDACTED]")
        self.assertEqual(read_segment(updated, "[1].content"), "[REDACTED]")
        self.assertEqual(read_segment(payload, "[1].content"), "secret")
        self.assertEqual(write_segment(payload, "[9].content", "x"), payload)
        self.assertIsNone(read_segment(payload, "[9].content"))
        self.assertIsNone(read_segment(payload, "[1]"))

    def test_paths(self):
        """Test tokenize and resolve_path."""
        self.assertEqual(tokenize("[3].content[0].text"), [3, "content", 0, "text"])
        self.assertEqual(tokenize("choices[0].message.content"), ["choices", 0, "message", "content"])
        self.assertEqual(resolve_path({}, ""), (None, None))
