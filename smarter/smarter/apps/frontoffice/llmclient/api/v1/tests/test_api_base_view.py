"""
Test the guard branches of :class:`smarter.apps.frontoffice.llmclient.api.v1.views.base.LLMClientApiBaseViewSet`.

The view's request-derived properties are replaced, so that each guard is reached on its own.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import ExitStack
from http import HTTPStatus
from typing import Optional
from unittest.mock import MagicMock, PropertyMock, patch

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory, override_settings

from smarter.apps.backoffice.llmtool.chat_session import current_chat_session_id
from smarter.apps.backoffice.llmtool.end_user import current_end_user
from smarter.apps.backoffice.mcpserver.services import current_acting_user
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiErrorResponse,
    PromptChatApiPromptResponse,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    note_message,
)
from smarter.apps.backoffice.visitor.personalization import (
    VisitorProfile,
    current_visitor_profile,
)
from smarter.apps.core.account.models import ChargeTypes, UserProfile
from smarter.apps.core.account.tasks.queue import queue_create_charge
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.factories import platform_staff_profile_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.enum import (
    SCLIResponseMetadata,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.tests.base_classes import TestJournalQueuedTasksMixin
from smarter.apps.core.platform.api.token_authentication import (
    AUTHENTICATED_TOKEN_ATTRIBUTE,
)
from smarter.apps.frontoffice.llmclient.api.v1.views.base import LLMClientApiBaseViewSet
from smarter.apps.frontoffice.llmclient.api.v1.views.default import (
    DefaultLLMClientApiView,
)
from smarter.apps.frontoffice.llmclient.end_users import EndUser
from smarter.apps.frontoffice.llmclient.exceptions import SmarterLLMClientException
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.django import waffle
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, system_message, user_message
from smarter.lib.typing import SmarterDictType

MODULE = "smarter.apps.frontoffice.llmclient.api.v1.views.base"
HARNESS = "smarter.apps.backoffice.provider.services.text_completion.providers.smarter_compatible_client"


VIEW_MODULE = "smarter.apps.frontoffice.llmclient.api.v1.views.base"
PROMPTING_MODULE = "smarter.apps.frontoffice.llmclient.prompting.context"
"""The module of the view, where a test patches what it calls."""


class TestLLMClientApiBaseViewSet(TestAccountMixin):
    """Test the llmclient api base view's guards against missing or invalid context."""

    def view(self, **properties) -> LLMClientApiBaseViewSet:
        """A view whose named properties return the given values."""
        stack = ExitStack()
        self.addCleanup(stack.close)
        for name, value in properties.items():
            stack.enter_context(
                patch.object(LLMClientApiBaseViewSet, name, new_callable=PropertyMock, return_value=value)
            )
        return LLMClientApiBaseViewSet()

    def post_properties(self, **overrides) -> SmarterDictType:
        """Properties under which post() passes every guard."""
        properties = {
            "llmclient": MagicMock(),
            "chat_helper": self.anonymous_session(),
            "data": {"messages": []},
            "user": self.admin_user,
            "user_profile": self.user_profile,
            "account": self.account,
            "account_number": self.account.account_number,
            "plugins": [],
            "smarter_request": None,
            "name": "test",
            "session_key": "session",
        }
        properties.update(overrides)
        return properties

    @staticmethod
    def anonymous_session(helper: Optional[MagicMock] = None) -> MagicMock:
        """A chat helper whose session names no visitor, as a session does until its visitor agrees to a profile."""
        if helper is None:
            helper = MagicMock()
        helper.prompt.visitor_id = None
        return helper

    def post(self, **overrides):
        request = RequestFactory().post("/api/v1/llm-clients/1/prompt/")
        request.user = self.admin_user
        with patch(HARNESS):
            return self.view(**self.post_properties(**overrides)).post(request)

    def post_with_harness(self, handler, include_diagnostics: bool = False, **headers):
        """Post() with a prompt handler, and the given request headers."""
        request = RequestFactory().post("/api/v1/llm-clients/1/prompt/", **headers)
        request.user = self.admin_user
        with patch(HARNESS) as harness:
            harness.get_smarter_harness.return_value = handler
            view = self.view(**self.post_properties())
            view.include_diagnostics = include_diagnostics
            return view.post(request)

    @staticmethod
    def lambda_response(body: SmarterDictType, status: int = HTTPStatus.OK.value) -> SmarterDictType:
        """A prompt's Lambda style result, as the provider's handler returns it."""
        return {"isBase64Encoded": False, "statusCode": status, "headers": {}, "body": json.dumps(body)}

    @staticmethod
    def stream_events(response: StreamingHttpResponse) -> list[str]:
        """The frames of a streaming response."""

        content = response.streaming_content
        assert isinstance(content, AsyncIterator)

        async def collect():
            frames = []
            async for chunk in content:
                frames.append(chunk.decode() if isinstance(chunk, (bytes, bytearray)) else chunk)
            return frames

        return asyncio.run(collect())

    def test_post_returns_the_prompt_as_json(self):
        handler = MagicMock(return_value={"statusCode": HTTPStatus.OK.value, "body": "{}"})
        response = self.post_with_harness(handler, HTTP_X_SMARTER_CAPABILITIES="chat-contract-v1")
        self.assertNotIsInstance(response, StreamingHttpResponse)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(json.loads(response.content)["data"]["body"], "{}")

    def test_post_streams_the_prompt_to_a_client_that_accepts_server_sent_events(self):
        handler = MagicMock(return_value={"statusCode": HTTPStatus.UNAUTHORIZED.value, "body": "{}"})
        response = self.post_with_harness(
            handler, HTTP_ACCEPT="text/event-stream, application/json", HTTP_X_SMARTER_CAPABILITIES="chat-contract-v1"
        )
        self.assertIsInstance(response, StreamingHttpResponse)
        self.assertEqual(response["Content-Type"], "text/event-stream")
        frames = self.stream_events(response)
        handler.assert_called_once()
        result = json.loads(frames[-1].split("data: ", 1)[1])
        self.assertEqual(result["status"], HTTPStatus.UNAUTHORIZED.value)
        self.assertEqual(result["response"]["data"]["statusCode"], HTTPStatus.UNAUTHORIZED.value)

    def test_post_streams_a_failed_prompt_as_an_error_result(self):
        handler = MagicMock(side_effect=RuntimeError("the LLM is down"))
        response = self.post_with_harness(handler, HTTP_ACCEPT="text/event-stream")
        result = json.loads(self.stream_events(response)[-1].split("data: ", 1)[1])
        self.assertEqual(result["status"], HTTPStatus.INTERNAL_SERVER_ERROR.value)
        # the exception's text and stack trace are logged, never returned to a browser.
        error = result["response"]["error"]
        self.assertEqual(error["description"], "An error occurred while processing your prompt.")
        self.assertNotIn("stacktrace", error)
        self.assertNotIn("the LLM is down", json.dumps(result["response"]))

    def test_post_without_an_llmclient_is_not_found(self):
        self.assertEqual(self.post(llmclient=None).status_code, HTTPStatus.NOT_FOUND)

    def test_post_without_a_chat_helper_is_not_found(self):
        self.assertEqual(self.post(chat_helper=None).status_code, HTTPStatus.NOT_FOUND)

    def test_post_guards_raise(self):
        for overrides in (
            {"chat_helper": MagicMock(prompt=None)},
            {"user": MagicMock()},
            {"user_profile": MagicMock()},
        ):
            with self.subTest(overrides=list(overrides)):
                with self.assertRaises(SmarterLLMClientException):
                    self.post(**overrides)

    def test_post_without_a_json_body_is_a_bad_request(self):
        """Test that an empty or non-JSON body is the client's mistake, a 400, and not a server error."""
        bodies: tuple[object, ...] = (None, {}, "", "not a dict")
        for data in bodies:
            with self.subTest(data=data):
                response = self.post(data=data)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                error = json.loads(response.content)["error"]
                self.assertEqual(error["errorClass"], "PromptChatApiBadRequestError")

    def test_chat_helper_requires_a_session_or_llmclient(self):
        view = self.view(session_key=None, llmclient=None, smarter_request=None, name=None, user_profile=None)
        with self.assertRaises(SmarterLLMClientException):
            _ = view.chat_helper

    def test_llmclient_helper_requires_identifying_properties(self):
        view = self.view(url=None, llmclient_id=None, user_profile=None)
        self.assertIsNone(view.llmclient_helper)

    def test_llmclient_helper_for_an_unknown_llmclient(self):
        view = self.view(
            url=None, llmclient_id=999999999, name=None, smarter_request=None, session_key=None, user_profile=None
        )
        view._account = None
        view._user = None
        with patch(f"{MODULE}.LLMClientHelper", side_effect=LLMClient.DoesNotExist("nope")):
            with self.assertRaises(LLMClient.DoesNotExist):
                _ = view.llmclient_helper

    @staticmethod
    def falsy(**attributes) -> MagicMock:
        """A helper that exists but isn't ready, as for an anonymous request: its __bool__ is its readiness."""
        helper = TestLLMClientApiBaseViewSet.anonymous_session(MagicMock(**attributes))
        helper.__bool__.return_value = False
        return helper

    def test_helpers_that_are_not_ready_are_still_used(self):
        """Test that the helpers are tested with "is not None", not by truthiness."""
        llmclient = MagicMock()
        view = LLMClientApiBaseViewSet()
        helper = self.falsy(llmclient=llmclient)
        helper.name = "falsy"
        view._llmclient_helper = helper
        self.assertIs(view.llmclient_helper, helper)
        self.assertIs(view.llmclient, llmclient)
        self.assertEqual(view.name, "falsy")

        chat_helper = self.falsy()
        view._chat_helper = chat_helper
        self.assertIs(view.chat_helper, chat_helper)

    def test_post_with_a_chat_helper_that_is_not_ready(self):
        handler = MagicMock(return_value=self.lambda_response(self.COMPLETION))
        request = RequestFactory().post("/api/v1/llm-clients/1/prompt/")
        request.user = self.admin_user
        with patch(HARNESS) as harness:
            harness.get_smarter_harness.return_value = handler
            response = self.view(**self.post_properties(chat_helper=self.falsy())).post(request)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])

    def test_is_web_platform(self):
        request = MagicMock()
        request.get_host.return_value = "not-the-platform.example.com"
        self.assertFalse(self.view(smarter_request=request).is_web_platform)
        with patch(f"{MODULE}.smarter_settings") as settings:
            settings.environment_platform_domain = "not-the-platform.example.com"
            self.assertTrue(self.view(smarter_request=request).is_web_platform)

    COMPLETION = {
        "id": "chatcmpl-1",
        "choices": [{"index": 0, "finish_reason": "stop", "message": assistant_message("hi")}],
        "smarter": {
            "first_iteration": {"request": {"messages": [system_message("secret")]}},
            "second_iteration": {},
            "plugins": ["p"],
            "messages": [assistant_message("hi")],
        },
    }

    def test_post_strips_the_llm_requests_from_a_browser_response(self):
        handler = MagicMock(return_value=self.lambda_response(self.COMPLETION))
        body = json.loads(
            json.loads(self.post_with_harness(handler, HTTP_X_SMARTER_CAPABILITIES="chat-contract-v1").content)["data"][
                "body"
            ]
        )
        self.assertNotIn("first_iteration", body["smarter"])
        self.assertNotIn("second_iteration", body["smarter"])
        self.assertEqual(body["smarter"]["messages"], [assistant_message("hi")])

    def test_post_keeps_the_llm_requests_for_the_cli(self):
        handler = MagicMock(return_value=self.lambda_response(self.COMPLETION))
        response = self.post_with_harness(
            handler, include_diagnostics=True, HTTP_X_SMARTER_CAPABILITIES="chat-contract-v1"
        )
        body = json.loads(json.loads(response.content)["data"]["body"])
        self.assertIn("first_iteration", body["smarter"])

    def test_post_returns_version_2_of_the_contract_to_a_client_that_asks_for_it(self):
        handler = MagicMock(return_value=self.lambda_response(self.COMPLETION))
        response = self.post_with_harness(handler, HTTP_X_SMARTER_CAPABILITIES="chat-contract-v2")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        payload = PromptChatApiPromptResponse.model_validate(json.loads(response.content))
        self.assertEqual(payload.data.contract, 2)
        self.assertEqual(payload.data.messages[0].content, "hi")
        self.assertEqual(payload.data.plugins, ["p"])
        self.assertIsNone(payload.error)
        self.assertNotIn("secret", response.content.decode())

    def test_post_returns_version_2_by_default(self):
        handler = MagicMock(return_value=self.lambda_response(self.COMPLETION))
        payload = PromptChatApiPromptResponse.model_validate(json.loads(self.post_with_harness(handler).content))
        self.assertEqual(payload.data.contract, 2)

    def test_post_returns_a_failed_prompt_in_version_2_with_the_error_envelope(self):
        failure = {
            "error": {"status": 429, "message": "Rate limit reached."},
            "response": {
                "smarter": {
                    "messages": [
                        note_message("429 error: Rate limit reached.", role=OpenAIMessageKeys.SMARTER_ERROR_KEY)
                    ]
                }
            },
        }
        handler = MagicMock(return_value=self.lambda_response(failure, status=429))
        response = self.post_with_harness(handler, HTTP_X_SMARTER_CAPABILITIES="chat-contract-v2")
        self.assertEqual(response.status_code, 429)
        payload = PromptChatApiPromptResponse.model_validate(json.loads(response.content))
        assert payload.error is not None
        self.assertEqual(payload.error.description, "Rate limit reached.")
        self.assertEqual(payload.error.errorClass, "PromptChatApiLLMProviderError")
        self.assertEqual(payload.data.messages[0].role, OpenAIMessageKeys.SMARTER_ERROR_KEY)

    def test_post_errors_share_one_envelope(self):
        response = self.post(llmclient=None)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertEqual(error.errorClass, "PromptChatApiNotFoundError")
        self.assertNotIn("stacktrace", json.loads(response.content)["error"])


class TestLLMClientApiForDeployedHosts(
    TestAccountMixin, TestLLMClientQueuedTasksMixin, TestAccountQueuedTasksMixin, TestJournalQueuedTasksMixin
):
    """Test the prompt api as a deployed LLMClient's own host serves it, to anonymous clients and api keys."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_deployed_prompt_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)
        # update(), rather than save(), whose signals would deploy it.
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True)
        self.llmclient.refresh_from_db()
        # the default host's first label is the rfc1034 name, which LLMClientHelper resolves on its own.
        self.host = (
            f"{self.llmclient.rfc1034_compliant_name}.{self.account.account_number}."
            f"{smarter_settings.environment_api_domain}"
        )

    @staticmethod
    def prompt_handler(*args, **kwargs) -> SmarterDictType:  # pylint: disable=unused-argument
        """Answer a prompt, in place of the harness."""
        return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

    def post(self, user=None, session=None, api_key=None, **headers):
        """POST a prompt to the LLMClient's host, anonymously by default, with a session or an authenticated API key if given."""
        request = RequestFactory().post(
            "/prompt/",
            data=json.dumps({"messages": [user_message("hello")]}),
            content_type="application/json",
            HTTP_HOST=self.host,
            **headers,
        )
        request.user = user or AnonymousUser()
        if session is not None:
            request.session = session  # type: ignore[assignment]
        if api_key is not None:
            setattr(request, AUTHENTICATED_TOKEN_ATTRIBUTE, (b"token", user, api_key))
        handler = MagicMock(side_effect=self.prompt_handler)
        # the request's LLMClientRequests row is written by a Celery task, which TestLLMClientQueuedTasksMixin keeps
        # from the worker, where it would race the LLMClient's deletion in the test's cleanup.
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(HARNESS) as harness,
        ):
            harness.get_smarter_harness.return_value = handler
            response = DefaultLLMClientApiView.as_view()(request)
        assert isinstance(response, HttpResponse)
        return response, handler

    def test_anonymous_prompt(self):
        """Test that an anonymous client may prompt a deployed LLMClient without api keys, as its owner."""
        response, handler = self.post()
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        payload = PromptChatApiPromptResponse.model_validate(json.loads(response.content))
        self.assertEqual(payload.data.messages[0].content, "hi")
        handler.assert_called_once()
        self.assertEqual(handler.call_args.args[0], self.user_profile)
        # nobody is signed in, so the LLMClient's owner is charged for it.
        self.assertIsNone(handler.call_args.kwargs["prompting_user_profile"])
        self.assertIsNone(handler.call_args.kwargs["smarter_api_key"])

    def test_a_required_user(self):
        """An LLMClient that requires a known user prompts only for one, and keeps the session under their hash."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(authentication_mode="required")
        self.llmclient.refresh_from_db()
        response, handler = self.post()
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED, response.content[:500])
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertEqual(error.errorClass, "PromptChatApiUnauthorizedError")
        handler.assert_not_called()
        self.assertFalse(Prompt.objects.filter(llmclient=self.llmclient).exists())

        end_user = EndUser(user_id="ada", key="a" * 64)
        with patch(
            "smarter.apps.frontoffice.llmclient.end_users.authentication.verify_end_user_token", return_value=end_user
        ) as verify:
            response, handler = self.post(HTTP_X_SMARTER_USER_TOKEN="a-token")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        verify.assert_called_once_with(self.llmclient, "a-token")
        handler.assert_called_once()
        self.assertEqual(Prompt.objects.get(llmclient=self.llmclient).end_user, end_user.key)

    def test_the_tools_learn_who_the_user_is(self):
        """The user is known for the length of the prompt, and to no other."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(authentication_mode="optional")
        end_user = EndUser(user_id="ada", key="a" * 64)
        known = []

        def harness_handler(*args, **kwargs):  # pylint: disable=unused-argument
            known.append(current_end_user())
            return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

        with (
            patch(
                "smarter.apps.frontoffice.llmclient.end_users.authentication.verify_end_user_token",
                return_value=end_user,
            ),
            patch.object(TestLLMClientApiForDeployedHosts, "prompt_handler", side_effect=harness_handler),
        ):
            self.post(HTTP_X_SMARTER_USER_TOKEN="a-token")
            self.post()
        self.assertEqual(known, [end_user, None])
        self.assertIsNone(current_end_user())

    def test_the_prompt_knows_the_visitor_profile(self):
        """The visitor's profile, loaded from the session, is known for the length of the prompt, and to no other."""
        profile = VisitorProfile(llmclient_id=self.llmclient.pk, visitor_id=1)
        known = []

        def harness_handler(*args, **kwargs):  # pylint: disable=unused-argument
            known.append(current_visitor_profile())
            return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

        with patch.object(TestLLMClientApiForDeployedHosts, "prompt_handler", side_effect=harness_handler):
            # the view builds the prompt's contexts with prompt_context(), which loads the visitor's profile.
            with patch(f"{PROMPTING_MODULE}.load_visitor_profile", return_value=profile) as load:
                self.post()
            self.post()
        load.assert_called_once()
        self.assertEqual(known, [profile, None])
        self.assertIsNone(current_visitor_profile())

    def test_the_api_key_is_charged(self):
        """A prompt that a Smarter API key authenticated passes the key on, to be charged and budgeted."""
        api_key = SmarterAuthToken(key_id=uuid.uuid4())
        response, handler = self.post(user=self.admin_user, api_key=api_key)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(handler.call_args.kwargs["smarter_api_key"], api_key)

    def test_authenticated_prompt(self):
        response, handler = self.post(user=self.admin_user)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        handler.assert_called_once()

    def test_a_deployed_llmclient_is_charged_to_its_owner(self):
        """A prompt to a deployed LLMClient's own host is charged to its owner, even from a signed-in user."""
        response, handler = self.post(user=self.non_admin_user, session={SESSION_KEY: str(self.non_admin_user.pk)})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        handler.assert_called_once()
        self.assertEqual(handler.call_args.args[0], self.user_profile)
        self.assertIsNone(handler.call_args.kwargs["prompting_user_profile"])

    def workbench_view(self, is_web_platform: bool = True) -> DefaultLLMClientApiView:
        """A view of the prompt api, on the platform's own host or not."""
        patcher = patch.object(
            LLMClientApiBaseViewSet, "is_web_platform", new_callable=PropertyMock, return_value=is_web_platform
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return DefaultLLMClientApiView()

    def workbench_request(self, session_user_id=None):
        """A prompt's request, whose session's logged-in user is session_user_id."""
        request = RequestFactory().post("/api/v1/llm-clients/1/prompt/")
        request.user = self.non_admin_user
        request.session = {}  # type: ignore[assignment]
        if session_user_id is not None:
            request.session[SESSION_KEY] = session_user_id
        return request

    def test_the_workbench_is_charged_to_whoever_is_prompting(self):
        """In the workbench, the person who is prompting pays, not the LLMClient's owner."""
        view = self.workbench_view()
        request = self.workbench_request(str(self.non_admin_user.pk))
        self.assertTrue(view.is_workbench_request(request, self.non_admin_user))
        self.assertEqual(view.get_workbench_user_profile(request, self.non_admin_user), self.non_admin_user_profile)
        with patch(f"{MODULE}.UserProfile.get_cached_object", side_effect=UserProfile.DoesNotExist):
            self.assertIsNone(view.get_workbench_user_profile(request, self.non_admin_user))

    def test_only_the_workbench_is_charged_to_whoever_is_prompting(self):
        """Every other prompt is charged to the LLMClient's owner."""
        session_user_id = str(self.non_admin_user.pk)
        request = self.workbench_request(session_user_id)
        deployed_host_view = self.workbench_view(is_web_platform=False)
        self.assertFalse(deployed_host_view.is_workbench_request(request, self.non_admin_user))
        self.assertIsNone(deployed_host_view.get_workbench_user_profile(request, self.non_admin_user))
        view = self.workbench_view()
        cases = {
            "an anonymous user": (session_user_id, AnonymousUser()),
            "no user": (session_user_id, None),
            "an api key, which logs nobody in": (None, self.non_admin_user),
            "another user's session": (str(self.admin_user.pk), self.non_admin_user),
        }
        for name, (user_id, user) in cases.items():
            with self.subTest(name):
                request = self.workbench_request(user_id)
                self.assertFalse(view.is_workbench_request(request, user))
                self.assertIsNone(view.get_workbench_user_profile(request, user))
        request = self.workbench_request(session_user_id)
        del request.session
        self.assertFalse(view.is_workbench_request(request, self.non_admin_user))

    def test_staff_only_llmclient(self):
        """Only the platform's staff may prompt a staff-only LLMClient: anyone else is told it doesn't exist."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(staff_only=True)
        for user in (None, self.admin_user, self.non_admin_user):
            with self.subTest(user=user):
                response, handler = self.post(user=user)
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
                handler.assert_not_called()
        profile = platform_staff_profile_factory(self.admin_user)
        self.addCleanup(profile.delete)
        response, handler = self.post(user=self.admin_user)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        handler.assert_called_once()

    def test_private_llmclient(self):
        """A colleague is told that a private LLMClient doesn't exist, until it is deployed or shared."""
        private = LLMClient.SharingChoices.PRIVATE
        shared = LLMClient.SharingChoices.SHARED
        cases = (
            (private, False, HTTPStatus.NOT_FOUND),
            (private, True, HTTPStatus.OK),
            (shared, False, HTTPStatus.OK),
        )
        for sharing, deployed, expected in cases:
            with self.subTest(sharing=sharing, deployed=deployed):
                LLMClient.objects.filter(pk=self.llmclient.pk).update(sharing=sharing, deployed=deployed)
                response, _ = self.post(user=self.non_admin_user)
                self.assertEqual(response.status_code, expected)

    def test_the_prompt_runs_for_its_sender(self):
        """The prompt runs as the LLMClient's owner, but its MCP servers learn who sent it."""
        acting_users = []

        def handler(*args, **kwargs):
            acting_users.append(current_acting_user())
            return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

        request = RequestFactory().post(
            "/prompt/",
            data=json.dumps({"messages": [user_message("hello")]}),
            content_type="application/json",
            HTTP_HOST=self.host,
        )
        request.user = self.non_admin_user
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(HARNESS) as harness,
        ):
            harness.get_smarter_harness.return_value = MagicMock(side_effect=handler)
            response = DefaultLLMClientApiView.as_view()(request)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(acting_users, [self.non_admin_user])
        self.assertIsNone(current_acting_user())

    def test_the_tools_learn_the_chat_session(self):
        """The LLM's tools learn which chat session they answer, and only while they answer it."""
        sessions = []

        def handler(user_profile, prompt, *args, **kwargs):
            sessions.append((current_chat_session_id(), prompt.id))
            return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

        request = RequestFactory().post(
            "/prompt/",
            data=json.dumps({"messages": [user_message("hello")]}),
            content_type="application/json",
            HTTP_HOST=self.host,
        )
        request.user = self.non_admin_user
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(HARNESS) as harness,
        ):
            harness.get_smarter_harness.return_value = MagicMock(side_effect=handler)
            response = DefaultLLMClientApiView.as_view()(request)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(len(sessions), 1)
        chat_session_id, prompt_id = sessions[0]
        self.assertIsNotNone(chat_session_id)
        self.assertEqual(chat_session_id, prompt_id)
        self.assertIsNone(current_chat_session_id())

    def test_anonymous_prompt_of_an_undeployed_llmclient_is_not_found(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=False)
        response, handler = self.post()
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
        handler.assert_not_called()

    def prompt_with_journal(self, handler, journal_on: bool, user=None, api_key=None) -> HttpResponse:
        """
        POST a prompt to the LLMClient's host, with the ENABLE_JOURNAL switch on or off, and the others as they are.

        :param handler: The prompt's handler, which stands in for the provider's harness.
        :param journal_on: Whether the journal is on.
        :param user: The user, anonymous by default.
        :param api_key: The Smarter API key that authenticated the request, if any.
        :returns: The response.
        """
        switch_is_active = waffle.switch_is_active

        def journal_switch(switch_name: str) -> bool:
            if switch_name == waffle.SmarterWaffleSwitches.ENABLE_JOURNAL:
                return journal_on
            return switch_is_active(switch_name)

        request = RequestFactory().post(
            "/prompt/",
            data=json.dumps({"messages": [user_message("hello")]}),
            content_type="application/json",
            HTTP_HOST=self.host,
        )
        request.user = user or AnonymousUser()
        if api_key is not None:
            setattr(request, AUTHENTICATED_TOKEN_ATTRIBUTE, (b"token", user, api_key))
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch("smarter.lib.django.waffle.switch_is_active", side_effect=journal_switch),
            patch(HARNESS) as harness,
        ):
            harness.get_smarter_harness.return_value = MagicMock(side_effect=handler)
            response = DefaultLLMClientApiView.as_view()(request)
        assert isinstance(response, HttpResponse)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        return response

    def test_the_prompts_journal_entry_and_charges_share_one_key(self):
        """A prompt's journal entry is its LLMClient's, and the charges its harness queues carry its key."""
        llmclient_locator = self.llmclient.record_locator
        api_key = SmarterAuthToken(key_id=uuid.uuid4())

        def handler(*args, **kwargs):
            # as ProviderCharges._create_charge_by_type does: no journal_key, which is the journal context's.
            queue_create_charge(
                llmclient_locator,
                ChargeTypes.PROMPT_COMPLETION.value,
                10,
                5,
                15,
                provider="openai",
                model="gpt-6-luna",
            )
            return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

        response = self.prompt_with_journal(handler, journal_on=True, user=self.admin_user, api_key=api_key)
        body = json.loads(response.content)
        key = body[SmarterJournalApiResponseKeys.METADATA][SCLIResponseMetadata.KEY]
        delay = self.journal_tasks["create_journal_entry"].delay
        delay.assert_called_once()
        entry = delay.call_args.args[0]
        self.assertEqual(entry["key"], key)
        self.assertEqual(entry["resource_locator"], llmclient_locator)
        self.assertEqual(entry["api_key_locator"], api_key.record_locator)
        self.assertEqual(entry["thing"], SmarterJournalThings.LLM_CLIENT.value)
        self.assertEqual(entry["command"], SmarterJournalCliCommands.PROMPT.value)
        [charge] = self.account_calls("create_charge")
        self.assertEqual(charge["journal_key"], key)
        self.assertEqual(charge["resource_locator"], llmclient_locator)

    def test_a_prompt_has_no_journal_key_while_the_journal_is_off(self):
        """While the journal is off, nothing is journaled, and the prompt's charges carry no key."""
        llmclient_locator = self.llmclient.record_locator

        def handler(*args, **kwargs):
            queue_create_charge(llmclient_locator, ChargeTypes.PROMPT_COMPLETION.value, 10, 5, 15)
            return TestLLMClientApiBaseViewSet.lambda_response(TestLLMClientApiBaseViewSet.COMPLETION)

        self.prompt_with_journal(handler, journal_on=False)
        self.journal_tasks["create_journal_entry"].delay.assert_not_called()
        [charge] = self.account_calls("create_charge")
        self.assertIsNone(charge["journal_key"])
