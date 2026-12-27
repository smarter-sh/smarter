"""Test the message and the error that the journal extracts from a response, for a person to read."""

from pydantic import JsonValue

from smarter.apps.core.journal.messages import (
    MAX_MESSAGE_LENGTH,
    journal_failure,
    journal_message,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


def proxy_response(body: JsonValue) -> JsonValue:
    """Return a Proxy's journaled response, whose body is the provider's."""
    return {"status": 400, "elapsed": 0.2, "contentType": "application/json", "usage": None, "body": body}


class TestJournalMessage(SmarterTestBase):
    """
    Test the text that summarizes a journaled response: its message, or its error.

    The responses are plain dicts, in the shapes that the journal stores, so no entry is saved.
    """

    def test_the_message_or_the_error(self):
        self.assertEqual(journal_message({"message": "applied"}), "applied")
        self.assertEqual(journal_message({"error": {"description": "not found"}}), "not found")
        self.assertEqual(len(journal_message({"message": "x" * 999}) or ""), MAX_MESSAGE_LENGTH)
        without_message: list[JsonValue] = [None, [], {}, {"error": {"description": None}}]
        for nothing in without_message:
            self.assertIsNone(journal_message(nothing))


class TestJournalFailure(SmarterTestBase):
    """
    Test the class and message of the error in every shape of response that the journal stores.

    An error can come from Smarter's own api, from a Proxy, or from a provider, and each provider formats it
    differently. A stack trace is never returned, and a long message is shortened. :meth:`assert_failure` checks the
    result for one response document.
    """

    def assert_failure(self, response: JsonValue, error_class: str, message: str) -> None:
        """Assert the class and the message of a response's error."""
        failure = journal_failure(response)
        self.assertEqual((failure.error_class, failure.message), (error_class, message))

    def test_smarters_own_errors(self):
        """An error of the api, with or without a description, never with its stack trace."""
        error: JsonValue = {
            "errorClass": "SAMBrokerErrorNotFound",
            "description": "No such Guardrail",
            "stacktrace": "Traceback",
            "status": 404,
        }
        self.assert_failure(
            {"error": error, "api": "v1", "metadata": {}}, "SAMBrokerErrorNotFound", "No such Guardrail"
        )
        error = {
            "errorClass": "ValueError",
            "description": None,
            "stacktrace": "Traceback",
            "cause": "Python Exception",
        }
        self.assert_failure({"error": error, "api": "v1"}, "ValueError", "")

    def test_the_providers_errors(self):
        """Each provider's way of writing an error, in a Proxy's response."""
        openai: JsonValue = {
            "error": {"message": "Bad key", "type": "invalid_request_error", "code": "invalid_api_key"}
        }
        self.assert_failure(proxy_response(openai), "invalid_request_error", "Bad key")
        anthropic: JsonValue = {"type": "error", "error": {"type": "not_found_error", "message": "No model"}}
        self.assert_failure(proxy_response(anthropic), "not_found_error", "No model")
        gemini: JsonValue = [{"error": {"code": 400, "message": "Invalid key", "status": "INVALID_ARGUMENT"}}]
        self.assert_failure(proxy_response(gemini), "INVALID_ARGUMENT", "Invalid key")
        mistral: JsonValue = {"object": "error", "message": "Slow down", "type": "rate_limited", "code": "1300"}
        self.assert_failure(proxy_response(mistral), "rate_limited", "Slow down")
        problem: JsonValue = {"title": "Unauthorized", "detail": "No token", "status": 401}
        self.assert_failure(proxy_response(problem), "Unauthorized", "No token")
        self.assert_failure(proxy_response({"error": "model not loaded"}), "", "model not loaded")

    def test_a_proxys_own_error(self):
        """A request that a Proxy refused, or couldn't forward, has an error in place of a body."""
        error: JsonValue = {"message": "Budget spent", "type": "budget_exceeded", "param": None, "code": None}
        self.assert_failure({"status": 402, "elapsed": 0.1, "error": error}, "budget_exceeded", "Budget spent")

    def test_a_long_message_is_shortened(self):
        failure = journal_failure(proxy_response({"error": {"message": "x" * 999}}))
        self.assertEqual(len(failure.message), MAX_MESSAGE_LENGTH)

    def test_a_response_without_an_error(self):
        """A body that wasn't kept, or isn't JSON, gives nothing."""
        responses: list[JsonValue] = [
            None,
            [],
            "text",
            {"api": "v1", "data": {"statusCode": 429}},
            proxy_response(None),
            proxy_response("<html>"),
            proxy_response({"size": 99_999_999}),
        ]
        for response in responses:
            self.assert_failure(response, "", "")
