"""Test the journal of a Proxy, :mod:`smarter.apps.backoffice.proxy.journal`."""

from typing import Optional, cast
from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.proxy.exceptions import ProxyBudgetExceededError
from smarter.apps.backoffice.proxy.journal import (
    BodyCapture,
    journal_error,
    journal_event_stream,
    journal_proxy_request,
    journal_query,
    journal_response_body,
)
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.contract.const import JOURNAL_KEY_PATTERN
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.signals import journal_entry_failed
from smarter.lib import json
from smarter.lib.django.http.serializers import (
    MAX_SERIALIZED_BODY_SIZE,
    REDACTED_VALUE,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import user_message

from .base_classes import ProxyTestBase, get_test_text

CHAT_BODY = json.dumps({"model": "gpt-6-luna", "messages": [user_message("Hi")]}).encode()
RESPONSE = {"status": 200, "elapsed": 0.5, "usage": None, "body": {"id": "chatcmpl-1"}}


class TestBodyCapture(ProxyTestBase):
    """Test the capture of a body as it passes through."""

    def test_capture(self):
        captured = BodyCapture(True)
        captured.feed(b"data: 1\n\n")
        captured.feed(b"data: 2\n\n")
        self.assertEqual(captured.body, b"data: 1\n\ndata: 2\n\n")
        self.assertEqual(captured.size, 18)
        self.assertFalse(captured.is_too_large)

    def test_disabled(self):
        captured = BodyCapture(False)
        captured.feed(b"data: 1\n\n")
        self.assertEqual((captured.body, captured.size), (b"", 0))

    def test_too_large(self):
        """Test that a body larger than the journal keeps is dropped, and only its size kept."""
        captured = BodyCapture(True)
        captured.feed(b"x" * MAX_SERIALIZED_BODY_SIZE)
        captured.feed(b"y")
        self.assertEqual(captured.body, b"")
        self.assertTrue(captured.is_too_large)
        self.assertEqual(captured.size, MAX_SERIALIZED_BODY_SIZE + 1)
        self.assertEqual(
            journal_response_body(captured.body, "text/event-stream", captured.size),
            {"size": MAX_SERIALIZED_BODY_SIZE + 1},
        )


class TestJournalDocuments(ProxyTestBase):
    """Test the parts of a Proxy's journal entry."""

    def test_query(self):
        """Test that the query's credentials are redacted, and repeated parameters kept as a list."""
        query = journal_query("api-version=2024-10-21&key=AIza-secret&access_token=abc&tag=a&tag=b&tag=c&empty=")
        self.assertEqual(
            query,
            {
                "api-version": "2024-10-21",
                "key": REDACTED_VALUE,
                "access_token": REDACTED_VALUE,
                "tag": ["a", "b", "c"],
                "empty": "",
            },
        )
        self.assertEqual(journal_query(""), {})

    def test_event_stream(self):
        events = cast(list, journal_event_stream(get_test_text("openai-stream.txt")))
        self.assertEqual(events[0]["choices"][0]["delta"][OpenAIMessageKeys.MESSAGE_CONTENT_KEY], "Hel")
        self.assertEqual(events[-2]["usage"]["total_tokens"], 15)
        self.assertEqual(events[-1], "[DONE]")

    def test_anthropic_event_stream(self):
        """Test that the event lines of an Anthropic stream are skipped, and only their data kept."""
        events = cast(list, journal_event_stream(get_test_text("anthropic-stream.txt")))
        self.assertTrue(events)
        for event in events:
            self.assertIsInstance(event, dict)

    def test_event_stream_redacts(self):
        events = journal_event_stream(b'data: {"api_key": "sk-123", "text": "hi"}\n\ndata:\n\n: comment\n')
        self.assertEqual(events, [{"api_key": REDACTED_VALUE, "text": "hi"}])

    def test_response_body(self):
        self.assertEqual(journal_response_body(b'{"id": "x"}', "application/json"), {"id": "x"})
        self.assertEqual(journal_response_body(b"\x00\xffmp3", "audio/mpeg"), {"size": 5})
        self.assertIsNone(journal_response_body(b"", "application/json"))
        self.assertEqual(journal_response_body(b"data: [DONE]\n\n", "text/event-stream; charset=utf-8"), ["[DONE]"])

    def test_error(self):
        error = ProxyBudgetExceededError("Proxy p: a budget forbids more charges.")
        document = journal_error(error, 0.12345)
        self.assertEqual(document["status"], 402)
        self.assertEqual(document["elapsed"], 0.123)
        self.assertEqual(document["error"]["code"], ProxyBudgetExceededError.code)


@patch("smarter.lib.django.waffle.switch_is_active", return_value=True)
@patch("smarter.apps.backoffice.proxy.journal.queue_journal_entry")
class TestJournalProxyRequest(ProxyTestBase):
    """Test the queuing of a Proxy's journal entries."""

    def journal_request(self, proxy, status: int = 200, **kwargs) -> Optional[str]:
        return journal_proxy_request(
            proxy,
            self.non_admin_user_profile,
            "POST",
            "chat/completions",
            query_string="key=AIza-secret",
            request_body=CHAT_BODY,
            status=status,
            response=RESPONSE,
            **kwargs,
        )

    def test_journaled(self, queue: MagicMock, _switch: MagicMock):
        proxy = self.proxy("test_journal_journaled")
        key = self.journal_request(proxy)
        queue.assert_called_once()
        record = queue.call_args.args[0]
        self.assertEqual(record.key, key)
        self.assertEqual(record.thing, SmarterJournalThings.PROXY.value)
        self.assertEqual(record.command, SmarterJournalCliCommands.PASSTHROUGH.value)
        self.assertEqual(record.user_id, self.non_admin_user_profile.user.pk)
        self.assertEqual(record.status_code, 200)
        self.assertEqual(
            record.request,
            {
                "proxy": proxy.name,
                "method": "POST",
                "path": "chat/completions",
                "query": {"key": REDACTED_VALUE},
                "body": json.loads(CHAT_BODY),
            },
        )
        self.assertEqual(record.response, RESPONSE)
        self.assertNotIn("AIza-secret", json.dumps(record.model_dump(mode="json")))
        self.assertRegex(record.key, JOURNAL_KEY_PATTERN)
        self.assertEqual(record.resource_locator, proxy.record_locator)
        self.assertEqual(record.api_key_locator, "")
        self.assertIsNone(record.duration_ms)

    def test_duration(self, queue: MagicMock, _switch: MagicMock):
        """The entry has the seconds that the request took, in milliseconds."""
        self.journal_request(self.proxy("test_journal_duration"), elapsed=1.2345)
        record = queue.call_args.args[0]
        self.assertEqual(record.duration_ms, 1234)

    def test_key_and_api_key(self, queue: MagicMock, _switch: MagicMock):
        """The entry has the key that the request's charges carry, and the Smarter API key that sent it."""
        proxy = self.proxy("test_journal_key_and_api_key")
        journal_key = new_journal_key()
        api_key_locator = "smarterauthtoken-6b1f9a52-1d1c-4c58-9b0e-1c1f2a3b4c5d"
        key = self.journal_request(proxy, key=journal_key, api_key_locator=api_key_locator)
        self.assertEqual(key, journal_key)
        record = queue.call_args.args[0]
        self.assertEqual(record.key, journal_key)
        self.assertEqual(record.api_key_locator, api_key_locator)
        self.assertEqual(record.resource_locator, proxy.record_locator)

    def test_without_bodies(self, queue: MagicMock, _switch: MagicMock):
        proxy = self.proxy("test_journal_without_bodies", journal_bodies=False)
        self.journal_request(proxy)
        record = queue.call_args.args[0]
        self.assertNotIn("body", record.request)

    def test_journal_switched_off(self, queue: MagicMock, switch: MagicMock):
        switch.return_value = False
        proxy = self.proxy("test_journal_switched_off")
        self.assertIsNone(self.journal_request(proxy))
        queue.assert_not_called()

    def test_failure(self, queue: MagicMock, _switch: MagicMock):
        """Test that a journal entry that can't be queued sends journal_entry_failed, and is never raised."""
        queue.side_effect = RuntimeError("the broker is down, and so is the database")
        receiver = MagicMock()
        journal_entry_failed.connect(receiver, weak=False)
        self.addCleanup(journal_entry_failed.disconnect, receiver)
        proxy = self.proxy("test_journal_failure")
        self.assertIsNone(self.journal_request(proxy, status=429))
        receiver.assert_called_once()
        kwargs = receiver.call_args.kwargs
        self.assertEqual(kwargs["status"], 429)
        self.assertEqual(kwargs["thing"], SmarterJournalThings.PROXY.value)
        self.assertEqual(kwargs["command"], SmarterJournalCliCommands.PASSTHROUGH.value)
        self.assertIsInstance(kwargs["error"], RuntimeError)
