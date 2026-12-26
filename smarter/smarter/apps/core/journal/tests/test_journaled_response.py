"""Test the journaled JSON responses and the errors that they log."""

from http import HTTPStatus
from unittest.mock import Mock, patch

from django.test import RequestFactory

from smarter.apps.core.journal.context import journal_context
from smarter.apps.core.journal.contract.const import JOURNAL_KEY_PATTERN
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
    warn_if_unlinked_prompt,
)
from smarter.apps.core.journal.middleware import REQUEST_STARTED_ATTRIBUTE
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSmarterJournaledJsonResponse(SmarterTestBase):
    """
    Test that SmarterJournaledJsonResponse queues a journal entry only while the journal is on.

    The tests cover an authenticated user, an anonymous one, and the waffle switch off. The switch, the API key lookup
    and the function that queues the entry are patched, so nothing is saved; ``test_journaled_response_enabled`` tests
    the saved entries.
    """

    # a Mock request isn't authenticated by an API key, but its auto-created attributes look like one.
    @patch("smarter.apps.core.journal.http.authenticated_api_key", return_value=None)
    @patch("smarter.apps.core.journal.http.waffle")
    @patch("smarter.apps.core.journal.http.queue_journal_entry")
    def test_response_with_authenticated_user(self, mock_queue, mock_waffle, mock_api_key):
        mock_waffle.switch_is_active.return_value = True
        mock_request = Mock()
        mock_request.user.is_authenticated = True
        mock_request.user.pk = 1
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        setattr(mock_request, REQUEST_STARTED_ATTRIBUTE, None)

        data: SmarterDictType = {}
        resp = SmarterJournaledJsonResponse(
            request=mock_request,
            data=data,
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.CREATED,
        )
        self.assertEqual(resp.status_code, HTTPStatus.CREATED)
        data = json.loads(resp.content.decode("utf-8"))
        self.assertIn("api", data)
        record = mock_queue.call_args.args[0]
        self.assertEqual(data["metadata"]["key"], record.key)
        self.assertRegex(record.key, JOURNAL_KEY_PATTERN)
        mock_api_key.assert_called_once_with(mock_request)
        self.assertEqual(record.api_key_locator, "")

    # a Mock request isn't authenticated by an API key, but its auto-created attributes look like one.
    @patch("smarter.apps.core.journal.http.authenticated_api_key", return_value=None)
    @patch("smarter.apps.core.journal.http.waffle")
    @patch("smarter.apps.core.journal.http.queue_journal_entry")
    def test_response_with_anonymous_user(self, mock_queue, mock_waffle, mock_api_key):
        mock_waffle.switch_is_active.return_value = True
        mock_request = Mock()
        mock_request.user.is_authenticated = False
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        setattr(mock_request, REQUEST_STARTED_ATTRIBUTE, None)

        data: SmarterDictType = {}
        resp = SmarterJournaledJsonResponse(
            request=mock_request,
            data=data,
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.OK,
        )
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        data = json.loads(resp.content.decode("utf-8"))
        self.assertIn("api", data)
        record = mock_queue.call_args.args[0]
        self.assertEqual(data["metadata"]["key"], record.key)
        self.assertRegex(record.key, JOURNAL_KEY_PATTERN)
        mock_api_key.assert_called_once_with(mock_request)
        self.assertEqual(record.api_key_locator, "")

    @patch("smarter.apps.core.journal.http.waffle")
    def test_response_waffle_inactive(self, mock_waffle):
        mock_waffle.switch_is_active.return_value = False
        mock_request = Mock()
        mock_request.user.is_authenticated = True
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        data: SmarterDictType = {}
        resp = SmarterJournaledJsonResponse(
            request=mock_request,
            data=data,
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.OK,
        )
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        response_json = json.loads(resp.content.decode("utf-8"))
        self.assertIn("api", response_json)
        self.assertIn("thing", response_json["metadata"])
        self.assertIn("metadata", response_json)


class TestSmarterJournaledJsonErrorResponse(SmarterTestBase):
    """
    Test what an error response sends to the client, and what it logs.

    A server error is logged at ERROR with its stack trace, which may be omitted from the response. A note for the
    client is sent but never logged, and a session key in the url is masked in both. The tests read the messages from a
    patched logger.
    """

    @patch("smarter.apps.core.journal.http.logger")
    def test_error_response(self, mock_logger):
        mock_request = Mock()
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        exc = Exception("fail")
        resp = SmarterJournaledJsonErrorResponse(
            request=mock_request,
            e=exc,
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.UNAUTHORIZED,
            stack_trace="trace",
        )
        self.assertEqual(resp.status_code, HTTPStatus.UNAUTHORIZED)
        data = json.loads(resp.content.decode("utf-8"))
        # {'errorClass': 'Exception', 'stacktrace': 'trace', 'description': '', 'status': '401', 'args': 'url=http://testserver/api/', 'cause': 'Python Exception', 'context': 'thing=thing, command=command'}
        self.assertIn("error", data)
        self.assertIn("stacktrace", data["error"])
        self.assertIn("errorClass", data["error"])
        self.assertEqual(str(data["error"]["status"]), str(HTTPStatus.UNAUTHORIZED))
        # a client error is a warning, logged without its stack trace.
        mock_logger.error.assert_not_called()
        mock_logger.warning.assert_called_once()
        self.assertIn("Exception", str(mock_logger.warning.call_args))
        self.assertNotIn("trace", str(mock_logger.warning.call_args))

    @patch("smarter.apps.core.journal.http.logger")
    def test_error_response_masks_the_session_key(self, mock_logger):
        """The error's url, which is journaled and sent to the client, has its session key masked."""
        session_key = "77846410f51045319bd666642e325c05"
        request = RequestFactory().get(f"/config/?session_key={session_key}")
        resp = SmarterJournaledJsonErrorResponse(
            request=request,
            e=Exception("fail"),
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.BAD_REQUEST,
        )
        data = json.loads(resp.content.decode("utf-8"))
        self.assertEqual(data["error"]["args"], "url=http://testserver/config/?session_key=****325c05")
        self.assertNotIn(session_key, resp.content.decode("utf-8"))
        self.assertNotIn(session_key, str(mock_logger.mock_calls))

    @patch("smarter.apps.core.journal.http.logger")
    def test_server_error_response_is_logged_as_an_error(self, mock_logger):
        """Test that a 5xx is logged at ERROR, with its stack trace."""
        mock_request = Mock()
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        resp = SmarterJournaledJsonErrorResponse(
            request=mock_request,
            e=Exception("fail"),
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            stack_trace="trace",
        )
        self.assertEqual(resp.status_code, HTTPStatus.INTERNAL_SERVER_ERROR)
        mock_logger.warning.assert_not_called()
        mock_logger.error.assert_called_once()
        self.assertIn("trace", str(mock_logger.error.call_args))

    @patch("smarter.apps.core.journal.http.logger")
    def test_error_response_without_stack_trace(self, mock_logger):
        """Test that include_stack_trace=False logs a server error's stack trace, but leaves it out of the response."""
        mock_request = Mock()
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        resp = SmarterJournaledJsonErrorResponse(
            request=mock_request,
            e=Exception("fail"),
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.BAD_GATEWAY,
            stack_trace="trace",
            description="Upstream failed.",
            include_stack_trace=False,
        )
        data = json.loads(resp.content.decode("utf-8"))
        self.assertNotIn("stacktrace", data["error"])
        self.assertEqual(data["error"]["description"], "Upstream failed.")
        self.assertIn("trace", str(mock_logger.error.call_args))

    @patch("smarter.apps.core.journal.http.logger")
    def test_client_note_is_sent_but_not_logged(self, mock_logger):
        """Test that a client_note starts the description that the client receives, and is never logged."""
        mock_request = Mock()
        mock_request.build_absolute_uri.return_value = "http://testserver/api/"
        mock_request.META = {}
        mock_request.GET = {}
        mock_request.POST = {}
        mock_request.COOKIES = {}
        mock_request.headers = {}
        note = "Please contact support@example.com."
        resp = SmarterJournaledJsonErrorResponse(
            request=mock_request,
            e=Exception("fail"),
            thing="thing",
            command="command",  # type: ignore[arg-type]  # a plain string stands in for the command
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            stack_trace="trace",
            description="Something broke.",
            client_note=note,
        )
        data = json.loads(resp.content.decode("utf-8"))
        self.assertEqual(data["error"]["description"], f"{note} Something broke.")
        mock_logger.error.assert_called_once()
        logged = str(mock_logger.error.call_args)
        self.assertIn("Something broke.", logged)
        self.assertNotIn("support@example.com", logged)


class TestWarnIfUnlinkedPrompt(SmarterTestBase):
    """
    Test that an LLMClient prompt that is journaled outside a journal context is logged.

    Without a context, the prompt's entry and its charges have no key in common, so the charges can't be attributed to
    it. The tests patch the logger and the journal's switch.
    """

    def test_an_llmclient_prompt_outside_a_context_is_logged(self):
        with patch("smarter.apps.core.journal.http.logger") as logger:
            warn_if_unlinked_prompt(SmarterJournalThings.LLM_CLIENT, SmarterJournalCliCommands.PROMPT)
        logger.warning.assert_called_once()

    def test_inside_a_context_nothing_is_logged(self):
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=True):
            with journal_context("llmclient-rMTAwMDAwMQx"):
                with patch("smarter.apps.core.journal.http.logger") as logger:
                    warn_if_unlinked_prompt("LLMClient", "prompt")
        logger.warning.assert_not_called()

    def test_other_entries_are_not_logged(self):
        """A cli command, or the cli's own Prompt entry that wraps an LLMClient's, has no context of its own."""
        with patch("smarter.apps.core.journal.http.logger") as logger:
            warn_if_unlinked_prompt(SmarterJournalThings.PROMPT, SmarterJournalCliCommands.PROMPT)
            warn_if_unlinked_prompt(SmarterJournalThings.LLM_CLIENT, SmarterJournalCliCommands.APPLY)
            warn_if_unlinked_prompt(None, None)
        logger.warning.assert_not_called()
