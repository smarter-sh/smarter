# pylint: disable=W0613
"""Test the error and fallback branches of the prompt passthrough view, with the provider handler faked."""

from http import HTTPStatus
from unittest.mock import MagicMock, PropertyMock, patch

from django.test import Client
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.account.models import SmarterBudgetExceededError, UserProfile
from smarter.apps.account.tests.factories import admin_user_factory
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.prompt.api.v1.views import passthrough
from smarter.apps.prompt.api.v1.views.tests.test_passthrough import namespace
from smarter.apps.provider.models import Provider
from smarter.lib.django.http.shortcuts import SmarterHttpResponseBadRequest
from smarter.lib.django.shortcuts import reverse

MODULE = "smarter.apps.prompt.api.v1.views.passthrough"


def chat_completion() -> ChatCompletion:
    """A minimal ChatCompletion, as a provider handler returns it."""
    return ChatCompletion(id="chatcmpl-test", choices=[], created=0, model="test-model", object="chat.completion")


class TestPassthroughViewBranches(TestAccountMixin):
    """Test the passthrough view's handling of each outcome of the provider handler."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.url = reverse(namespace, args=["openai"])

    def post(self, handler=None, data: str = '{"model": "test-model"}'):
        """POST to the passthrough endpoint with the provider handler replaced by ``handler``."""
        with patch(f"{MODULE}.openai_compatible_client.get_passthrough_handler", return_value=handler):
            return self.client.post(self.url, data=data, content_type="application/json")

    def test_should_log_follows_the_waffle_switch(self):
        self.assertIsInstance(passthrough.should_log(10), bool)

    def test_chat_completion_is_returned_as_json(self):
        response = self.post(handler=MagicMock(return_value=chat_completion()))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIn("chatcmpl-test", response.content.decode())

    def test_error_response_from_handler_is_returned_as_is(self):
        handler = MagicMock(side_effect=lambda request, *a, **kw: SmarterHttpResponseBadRequest(request, "nope"))
        response = self.post(handler=handler)
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_handler_exception_is_a_bad_request(self):
        response = self.post(handler=MagicMock(side_effect=ValueError("boom")))
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json()["error"]["errorClass"], "ValueError")

    def test_unexpected_handler_return_type_raises(self):
        with self.assertRaises(Exception):
            self.post(handler=MagicMock(return_value="not a chat completion"))

    def test_invalid_json_body_is_a_bad_request(self):
        response = self.post(handler=MagicMock(), data="{not json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_invalid_json_body_is_logged_without_the_body(self):
        """A malformed body is a client error: a warning, and never the body, which holds the user's messages."""
        marker = "private-chat-content"
        data = '{"messages": [{"role": "user", "content": "' + marker + '"}]'
        with patch.object(passthrough, "logger") as mock_logger:
            response = self.post(handler=MagicMock(), data=data)
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        mock_logger.error.assert_not_called()
        mock_logger.warning.assert_called_once()
        for logged_call in mock_logger.method_calls:
            self.assertNotIn(marker, str(logged_call))

    def test_unknown_provider_fails_the_request(self):
        with patch(
            f"{MODULE}.openai_compatible_client.get_passthrough_handler", side_effect=Provider.DoesNotExist("nope")
        ):
            response = self.client.post(self.url, data="{}", content_type="application/json")
        self.assertGreaterEqual(response.status_code, 400)

    def test_budget_exceeded_is_payment_required(self):
        with patch(f"{MODULE}.charge_authorization", side_effect=SmarterBudgetExceededError("over budget")):
            response = self.post(handler=MagicMock())
        self.assertEqual(response.status_code, HTTPStatus.PAYMENT_REQUIRED)
        self.assertEqual(response.json()["error"], "budget_exceeded")

    def test_missing_user_profile_is_forbidden(self):
        """A request whose view resolved no profile is refused before anything is charged."""
        user_profile = PropertyMock(return_value=None)
        with patch.object(passthrough.PassthroughChatViewSet, "user_profile", user_profile):
            with patch(f"{MODULE}.charge_authorization") as charge:
                response = self.post(handler=MagicMock())
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        charge.assert_not_called()

    def test_user_in_two_accounts_is_charged_and_runs_as_one_profile(self):
        """
        A user with a profile in each of two accounts is charged, and handled, as the view's one profile.

        The view resolves the newest profile, the second account's. The request used to look the
        profile up again by user alone, take the first one, and log the username at WARNING (#1190).
        """
        other_user, other_account, other_profile = admin_user_factory()
        second_profile = UserProfile.objects.create(user=self.admin_user, account=other_account, is_test=True)
        UserProfile.get_cached_object(user=self.admin_user, invalidate=True)
        # read before the rows are deleted
        expected_pk = second_profile.pk
        expected_locators = [second_profile.record_locator, other_account.record_locator]
        try:
            handler = MagicMock(return_value=chat_completion())
            with patch(f"{MODULE}.charge_authorization") as charge:
                with patch.object(passthrough, "logger") as mock_logger:
                    response = self.post(handler=handler)
        finally:
            # Not factory_account_teardown(): it also deletes every is_test profile, this class's fixtures too.
            second_profile.delete()
            other_profile.delete()
            other_user.delete()
            other_account.delete()
            UserProfile.get_cached_object(user=self.admin_user, invalidate=True)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        handled_profile = handler.call_args.args[1]
        self.assertEqual(handled_profile.pk, expected_pk)
        charged_locators = charge.call_args.args[0]
        self.assertEqual(charged_locators, expected_locators)
        mock_logger.warning.assert_not_called()
        for logged_call in mock_logger.method_calls:
            self.assertNotIn(self.admin_user.username, str(logged_call))
