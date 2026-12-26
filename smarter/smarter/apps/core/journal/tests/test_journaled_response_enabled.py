"""Test the journaled json responses of :mod:`smarter.apps.core.journal.http` with the journal switch on."""

import time
from http import HTTPStatus
from typing import Optional
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import journal_context
from smarter.apps.core.journal.enum import (
    SCLIResponseMetadata,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.journal.middleware import REQUEST_STARTED_ATTRIBUTE
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.tasks.entries import write_journal_entry
from smarter.apps.core.platform.api.token_authentication import (
    AUTHENTICATED_TOKEN_ATTRIBUTE,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.django.http.serializers import HttpAuthenticatedRequestSerializer
from smarter.lib.openai.messages import messages_json, user_message
from smarter.lib.unittest.narrowing import json_object


class TestJournaledResponses(TestAccountMixin):
    """
    Test the journal entry that each journaled response saves, and that a journal failure never fails a response.

    An entry has the request, the response, the user, the API key that authenticated the request, its duration, and the
    key and resource of the current journal context. :meth:`setUp` turns the journal's switch on and saves each entry
    immediately, instead of queuing it; :meth:`journal` returns the entry of a response, found by its key.
    """

    smarter_auth_token: SmarterAuthToken
    token_key: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.smarter_auth_token, cls.token_key = SmarterAuthToken.objects.create(
            user_profile=cls.user_profile,
            name=cls.name,
            user=cls.admin_user,
            description="TestJournaledResponses() test api key",
        )  # type: ignore

    @classmethod
    def tearDownClass(cls):
        try:
            cls.smarter_auth_token.delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        patcher = patch("smarter.lib.django.waffle.switch_is_active", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # .delay() isn't eager in tests: save the entry in this process, in the test database.
        queue_patcher = patch(
            "smarter.apps.core.journal.http.queue_journal_entry",
            side_effect=lambda record, sources=(): write_journal_entry(record),
        )
        queue_patcher.start()
        self.addCleanup(queue_patcher.stop)
        self.factory = RequestFactory()

    def request(self, user=None):
        request = self.factory.post("/api/v1/cli/apply/", HTTP_HOST="localhost:9357")
        request.user = user or AnonymousUser()
        return request

    def journal(self, response) -> SAMJournal:
        key = json.loads(response.content)[SmarterJournalApiResponseKeys.METADATA][SCLIResponseMetadata.KEY]
        journal = SAMJournal.objects.get(key=key)
        self.addCleanup(journal.delete)
        return journal

    def test_authenticated_request(self):
        """Test that an authenticated request is journaled, with its user and status code."""
        response = SmarterJournaledJsonResponse(
            request=self.request(self.admin_user),
            data={"data": {"a": 1}},
            thing="Guardrail",
            command=SmarterJournalCliCommands.APPLY,
            status=HTTPStatus.OK,
        )
        journal = self.journal(response)
        self.assertEqual(journal.user, self.admin_user)
        self.assertEqual(journal.command, "apply")
        stored = journal.response
        assert isinstance(stored, dict)
        self.assertEqual(stored["data"], {"a": 1})
        self.assertEqual(journal.status_code, HTTPStatus.OK)
        metadata = json.loads(response.content)[SmarterJournalApiResponseKeys.METADATA]
        self.assertEqual(metadata["command"], "apply")
        self.assertEqual(metadata["thing"], "Guardrail")

    def test_duration(self):
        """The entry has the time since the request started, else since its context was opened, else none."""
        request = self.request(self.admin_user)

        def entry() -> SAMJournal:
            """Answer the request, and return its entry."""
            command = SmarterJournalCliCommands.GET
            response = SmarterJournaledJsonResponse(
                request=request, data={"data": {}}, thing="Guardrail", command=command
            )
            return self.journal(response)

        unknown = entry()
        self.assertIsNone(unknown.duration_ms)
        with journal_context():
            later = time.monotonic() + 2
            with patch("smarter.apps.core.journal.http.time.monotonic", return_value=later):
                in_context = entry()
        assert in_context.duration_ms is not None
        self.assertGreaterEqual(in_context.duration_ms, 1999)
        self.assertLess(in_context.duration_ms, 3000)
        setattr(request, REQUEST_STARTED_ATTRIBUTE, time.monotonic() - 60)
        with journal_context():
            timed = entry()
        assert timed.duration_ms is not None
        self.assertGreaterEqual(timed.duration_ms, 60_000)

    def test_anonymous_request(self):
        """Test that an anonymous request is journaled, without a user."""
        response = SmarterJournaledJsonResponse(
            request=self.request(),
            data={"data": []},
            thing="Guardrail",
            command=SmarterJournalCliCommands.GET,
            status=HTTPStatus.OK,
            content_type="application/json",
            not_a_response_kwarg=True,
        )
        journal = self.journal(response)
        self.assertEqual(journal.command, "get")
        self.assertIsNone(journal.user)

    def test_response_without_thing_or_command(self):
        """Test that a response without a thing or a command is journaled, with them blank."""
        response = SmarterJournaledJsonResponse(
            request=self.request(self.admin_user),
            data={"data": {"a": 1}},
            status=HTTPStatus.OK,
        )
        journal = self.journal(response)
        self.assertEqual(journal.thing, "")
        self.assertEqual(journal.command, "")

    def test_non_dict_data(self):
        """Test that data that isn't a dict or a list is wrapped in a 'response' key."""
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            response = SmarterJournaledJsonResponse(
                request=self.request(), data="a string", command=SmarterJournalCliCommands.GET, safe=False
            )
        self.assertEqual(json.loads(response.content)["response"], "a string")

    def test_list_data(self):
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            response = SmarterJournaledJsonResponse(
                request=self.request(), data=[1, 2], command=SmarterJournalCliCommands.GET
            )
        self.assertEqual(json.loads(response.content), [1, 2])

    def test_journal_error_is_not_raised(self):
        """Test that a failure to save the journal doesn't fail the response."""
        with (
            patch("smarter.apps.core.journal.http.queue_journal_entry", side_effect=Exception("db down")),
            patch("smarter.apps.core.journal.http.journal_entry_failed.send") as failed,
        ):
            response = SmarterJournaledJsonResponse(
                request=self.request(self.admin_user),
                data={"data": 1},
                command=SmarterJournalCliCommands.GET,
                status=HTTPStatus.OK,
            )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        # the response has no key, because its entry was neither queued nor saved.
        metadata = json.loads(response.content)[SmarterJournalApiResponseKeys.METADATA]
        self.assertNotIn(SCLIResponseMetadata.KEY, metadata)
        failed.assert_called_once()

    def test_large_response_is_journaled(self):
        """Test that a large response reads back unchanged."""
        messages = messages_json(user_message(f"message {i} " + "x" * 100) for i in range(20))
        data = {"data": {"messages": messages, "system": "s" * 2000}}
        response = SmarterJournaledJsonResponse(
            request=self.request(self.admin_user),
            data=data,
            thing="LLMClient",
            command=SmarterJournalCliCommands.PROMPT,
            status=HTTPStatus.OK,
        )
        journal = self.journal(response)
        reread = SAMJournal.objects.get(key=journal.key)
        stored = reread.response
        assert isinstance(stored, dict)
        self.assertEqual(stored["data"], data["data"])
        self.assertEqual(reread.thing, "LLMClient")

    def test_error_response(self):
        """Test the error response's description: from the exception's message, or as given."""
        cases: tuple[tuple[Optional[Exception], Optional[str], Optional[str]], ...] = (
            (SmarterValueError("a message"), None, "a message"),
            (ValueError("x"), "a description", "a description"),
            (ValueError("x"), None, None),
            (None, None, None),
        )
        for error, description, expected in cases:
            with self.subTest(error=error):
                response = SmarterJournaledJsonErrorResponse(
                    request=self.request(self.admin_user),
                    e=error,
                    thing="Guardrail",
                    command=SmarterJournalCliCommands.APPLY,
                    description=description,
                    status=HTTPStatus.BAD_REQUEST,
                )
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                body = json_object(json.loads(response.content), "body")
                error_body = json_object(body["error"], "error")
                self.assertEqual(error_body["description"], expected)
                self.assertEqual(self.journal(response).status_code, HTTPStatus.BAD_REQUEST)

    def test_error_response_cause_and_default_status(self):
        """Test that an error's cause is in the response, and that a status of 0 is a 500."""
        error = ValueError("failed")
        error.__cause__ = KeyError("missing")
        response = SmarterJournaledJsonErrorResponse(
            request=self.request(self.admin_user),
            e=error,
            command=SmarterJournalCliCommands.APPLY,
            status=0,
        )
        self.assertEqual(response.status_code, HTTPStatus.INTERNAL_SERVER_ERROR)
        body = json_object(json.loads(response.content), "body")
        error_body = json_object(body["error"], "error")
        self.assertEqual(error_body["cause"], "KeyError: 'missing'")
        self.journal(response)

    def test_request_that_cannot_be_serialized(self):
        """Test that a request that its serializer can't read is journaled with an empty request document."""
        with patch.object(HttpAuthenticatedRequestSerializer, "to_representation", side_effect=AttributeError("GET")):
            response = SmarterJournaledJsonResponse(
                request=self.request(self.admin_user),
                data={"data": 1},
                command=SmarterJournalCliCommands.GET,
            )
        journal = self.journal(response)
        self.assertEqual(journal.request, {})
        self.assertEqual(journal.user, self.admin_user)

    def test_request_without_a_user(self):
        """Test that a request that no authentication middleware saw is journaled as anonymous."""
        request = self.factory.post("/api/v1/cli/apply/", HTTP_HOST="localhost:9357")
        response = SmarterJournaledJsonResponse(
            request=request, data={"data": 1}, command=SmarterJournalCliCommands.GET
        )
        journal = self.journal(response)
        self.assertIsNone(journal.user)

    def test_entry_has_the_journal_contexts_key_and_resource(self):
        """Test that inside a journal context, the entry has the context's key, which the request's charges carry."""
        locator = "llmclient-rMTAwMDAwMQx"
        with journal_context(locator) as key:
            response = SmarterJournaledJsonResponse(
                request=self.request(self.admin_user),
                data={"data": {"a": 1}},
                thing="LLMClient",
                command=SmarterJournalCliCommands.PROMPT,
                status=HTTPStatus.OK,
            )
        journal = self.journal(response)
        self.assertIsNotNone(key)
        self.assertEqual(journal.key, key)
        self.assertEqual(journal.resource_locator, locator)

    def test_entry_outside_a_journal_context(self):
        """Test that outside a journal context, the entry has a new key, and no resource."""
        response = SmarterJournaledJsonResponse(
            request=self.request(self.admin_user),
            data={"data": {"a": 1}},
            thing="Guardrail",
            command=SmarterJournalCliCommands.APPLY,
            status=HTTPStatus.OK,
        )
        journal = self.journal(response)
        self.assertEqual(journal.resource_locator, "")

    def test_entry_has_the_authenticating_api_key(self):
        """Test that a request that a Smarter API key authenticated is journaled with the key's locator."""
        request = self.request(self.admin_user)
        authentication = (self.token_key.encode(), self.admin_user, self.smarter_auth_token)
        setattr(request, AUTHENTICATED_TOKEN_ATTRIBUTE, authentication)
        response = SmarterJournaledJsonResponse(
            request=request,
            data={"data": {"a": 1}},
            thing="Guardrail",
            command=SmarterJournalCliCommands.APPLY,
            status=HTTPStatus.OK,
        )
        journal = self.journal(response)
        self.assertEqual(journal.api_key_locator, self.smarter_auth_token.record_locator)

    def test_session_request_has_no_api_key(self):
        """Test that a request that a session authenticated, without an API key, is journaled without one."""
        response = SmarterJournaledJsonResponse(
            request=self.request(self.admin_user),
            data={"data": {"a": 1}},
            thing="Guardrail",
            command=SmarterJournalCliCommands.APPLY,
            status=HTTPStatus.OK,
        )
        journal = self.journal(response)
        self.assertEqual(journal.api_key_locator, "")
