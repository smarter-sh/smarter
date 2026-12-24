"""Test :mod:`smarter.apps.core.drf.receivers`, which log API keys by their public id and keep their caches current."""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.signals import broker_ready

RECEIVERS_LOGGER = "smarter.apps.core.drf.receivers.logger"


def logged_text(logger: MagicMock) -> str:
    """
    Return the arguments of every call to a patched logger, as one string.

    :param logger: The patched logger.
    :returns: The arguments, each as a string, joined with spaces.
    """
    arguments = []
    for logger_call in logger.mock_calls:
        for argument in logger_call.args:
            arguments.append(str(argument))
    return " ".join(arguments)


class TestAuthTokenReceivers(TestAccountMixin):
    """A new or deleted API key is logged at INFO, by its key_id and its user's id, never the username."""

    def test_create_edit_and_delete(self):
        with patch(RECEIVERS_LOGGER) as logger:
            token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
                user_profile=self.user_profile,
                name=f"test_receivers_{self.hash_suffix}",
                user=self.admin_user,
                description="test",
            )
            token.description = "edited"
            token.save()
            key_id = token.key_id
            token.delete()
        self.assertEqual(logger.info.call_count, 2)
        logger.debug.assert_called_once()
        text = logged_text(logger)
        self.assertIn(str(key_id), text)
        self.assertIn(f"user_id=%s {key_id} {self.admin_user.pk}", text)
        self.assertNotIn(self.admin_user.username, text)

    def test_broker_ready_is_logged_at_debug(self):
        broker = MagicMock()
        with patch(RECEIVERS_LOGGER) as logger:
            broker_ready.send(sender=SmarterAuthToken, broker=broker)
        logger.debug.assert_called_once()
        self.assertIn("SmarterAuthToken", logged_text(logger))
