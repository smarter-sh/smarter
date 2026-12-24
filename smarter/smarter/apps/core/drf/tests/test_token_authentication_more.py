"""Test SmarterTokenAuthentication's inactive tokens, get_user_from_request() and logging."""

from unittest.mock import MagicMock, patch

from django.test import RequestFactory
from rest_framework.exceptions import AuthenticationFailed

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.core.platform.api.token_authentication import (
    SmarterAnonymousUser,
    SmarterTokenAuthentication,
)

LOGGER = "smarter.apps.core.platform.api.token_authentication.logger"
"""The dotted path of the module's logger, which the logging tests patch."""


def logged_text(mock_logger: MagicMock) -> str:
    """
    Return every argument of every call to a patched logger, as one string.

    :param mock_logger: The patched logger.
    :returns: The arguments, as text, separated by spaces.
    """
    arguments = []
    for call in mock_logger.method_calls:
        for argument in call.args:
            arguments.append(str(argument))
    text = " ".join(arguments)
    return text


class TestSmarterTokenAuthenticationMore(ApiV1TestBase):
    """Test that an inactive token is refused, and that a request's user is found by its token."""

    def request(self, authorization=None):
        headers = {"HTTP_AUTHORIZATION": authorization} if authorization else {}
        return RequestFactory().get("/api/v1/", **headers)

    def test_inactive_token(self):
        self.token_record.deactivate()
        with self.assertRaises(AuthenticationFailed):
            SmarterTokenAuthentication().authenticate_credentials(self.token_key.encode())

    def test_invalid_token(self):
        with self.assertRaises(AuthenticationFailed):
            SmarterTokenAuthentication().authenticate_credentials(b"not-a-valid-token")

    def test_get_user_from_request(self):
        """Test that a request's user is found by its token, unless the token is inactive."""
        user = SmarterTokenAuthentication.get_user_from_request(self.request(f"Token {self.token_key}"))
        self.assertEqual(user, self.admin_user)
        self.token_record.deactivate()
        user = SmarterTokenAuthentication.get_user_from_request(self.request(f"Token {self.token_key}"))
        self.assertIsInstance(user, SmarterAnonymousUser)

    def test_get_user_from_request_anonymous(self):
        """Test that a request without a valid token is anonymous."""
        for authorization in (None, "Bearer abc", "Token not-a-token-key"):
            with self.subTest(authorization=authorization):
                user = SmarterTokenAuthentication.get_user_from_request(self.request(authorization))
                self.assertIsInstance(user, SmarterAnonymousUser)

    def test_authentication_logs_user_id_not_username(self):
        """Test that authenticating an active token logs the user's id, never their username (#1124)."""
        with patch(LOGGER) as mock_logger:
            SmarterTokenAuthentication().authenticate_credentials(self.token_key.encode())
        mock_logger.info.assert_called_with("authenticated user_id=%s", self.admin_user.pk)
        text = logged_text(mock_logger)
        self.assertNotIn(self.admin_user.username, text)

    def test_inactive_token_logs_user_id_not_username(self):
        """Test that refusing an inactive token logs the user's id, never their username (#1124)."""
        self.token_record.deactivate()
        with patch(LOGGER) as mock_logger:
            with self.assertRaises(AuthenticationFailed):
                SmarterTokenAuthentication().authenticate_credentials(self.token_key.encode())
        mock_logger.warning.assert_called_with(
            "token is not active for user_id=%s, token: %s",
            self.admin_user.pk,
            mock_logger.warning.call_args.args[2],
        )
        text = logged_text(mock_logger)
        self.assertNotIn(self.admin_user.username, text)
