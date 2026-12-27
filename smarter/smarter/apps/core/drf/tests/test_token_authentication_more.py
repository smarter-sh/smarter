"""
Test that an inactive or invalid API key is refused, and what is logged about the authentication.

The module covers :mod:`smarter.apps.core.platform.api.token_authentication`.
"""

from unittest.mock import MagicMock, patch

from rest_framework.exceptions import AuthenticationFailed

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.core.platform.api.token_authentication import (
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
    Test that authentication refuses an unusable token, and logs ids, not usernames.

    ``authenticate_credentials()`` refuses an inactive or invalid token with an error. The log identifies a user by id (#1124),
    because a username is often a person's name; the tests read the messages from a patched logger.
    """

    def test_inactive_token(self):
        self.token_record.deactivate()
        with self.assertRaises(AuthenticationFailed):
            SmarterTokenAuthentication().authenticate_credentials(self.token_key.encode())

    def test_invalid_token(self):
        with self.assertRaises(AuthenticationFailed):
            SmarterTokenAuthentication().authenticate_credentials(b"not-a-valid-token")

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
