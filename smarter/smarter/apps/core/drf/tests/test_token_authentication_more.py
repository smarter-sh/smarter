"""
Test the user of a request with an API key, and what is logged about the authentication.

The module covers :mod:`smarter.apps.core.platform.api.token_authentication`.
"""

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
    """
    Test how a request's user is found from its token, and that authentication logs ids, not usernames.

    ``get_user_from_request()`` never raises: a request with an inactive, invalid or missing token has an anonymous
    user. ``authenticate_credentials()`` refuses the same tokens with an error. The log identifies a user by id (#1124),
    because a username is often a person's name; the tests read the messages from a patched logger.

    :meth:`request` builds a request with an ``Authorization`` header.
    """

    def request(self, authorization=None):
        """
        Return a GET request to the API.

        :param authorization: The ``Authorization`` header, or None for a request without one.
        :returns: The request.
        """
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
        """Test that a request's user is the owner of its key, or anonymous if the key is inactive."""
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
        """Test that authenticating a key logs the user's id and not their username (#1124)."""
        with patch(LOGGER) as mock_logger:
            SmarterTokenAuthentication().authenticate_credentials(self.token_key.encode())
        mock_logger.info.assert_called_with("authenticated user_id=%s", self.admin_user.pk)
        text = logged_text(mock_logger)
        self.assertNotIn(self.admin_user.username, text)

    def test_inactive_token_logs_user_id_not_username(self):
        """Test that refusing an inactive key logs the user's id and not their username (#1124)."""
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
