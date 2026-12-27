"""Test :mod:`smarter.apps.core.secret.receivers`.

See :class:`smarter.lib.unittest.receivers.ReceiversTestMixin`.
"""

import logging
import re
from unittest.mock import MagicMock, patch

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret import receivers
from smarter.apps.core.secret.models import Secret
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.log_capture import WrappedLoggerCapture
from smarter.lib.unittest.receivers import ReceiversTestMixin

from .factories import (
    factory_secret_teardown,
    secret_factory,
)

RECEIVERS = "smarter.apps.core.secret.receivers"

REDACTED_BY_THE_LOG_COLLECTOR = re.compile(r"(?i)(?:^|[^a-z])secret[\"']?\s*[:=]")
"""The shape after which the log collector's rule redacts a value (loki.process "redact" in the Helm chart)."""


class TestSecretReceivers(ReceiversTestMixin, SmarterTestBase):
    """
    Test that every signal receiver of the secret app runs without an error.

    :class:`~smarter.lib.unittest.receivers.ReceiversTestMixin` finds the receivers and calls each with mock arguments.
    :class:`TestSecretLogging` tests what they log.
    """

    receivers_module = receivers
    # these serialize the Secret model instance that the SecretTransformer holds.
    skip = ("secret_saved_receiver", "secret_updated_receiver")


class TestSecretLogging(TestAccountMixin):
    """
    Test that the receivers log each change of a Secret once, and never its encrypted value.

    The ciphertext must not be logged, because the platform's key decrypts it. The tests also fix the level of each
    message, and its wording, because the log collector redacts text that follows ``Secret:``. Each test uses a real
    Secret and reads what the patched logger received.
    """

    def setUp(self):
        super().setUp()
        self.secret = secret_factory(self.user_profile, f"log_test_{self.hash_suffix}", "logging test", "plaintext")
        self.addCleanup(factory_secret_teardown, self.secret)
        self.ciphertext = bytes(self.secret.encrypted_value).decode()

    def logged(self, logger: MagicMock) -> str:
        return " ".join(str(arg) for call in logger.mock_calls for arg in call.args)

    def test_secret_log_dict(self):
        fields = receivers.secret_log_dict(self.secret)
        self.assertNotIn("encrypted_value", fields)
        self.assertEqual(fields["name"], self.secret.name)

    def test_post_save(self):
        with patch(f"{RECEIVERS}.logger") as logger:
            self.secret.save()
        self.assertIn(self.secret.name, self.logged(logger))
        self.assertNotIn(self.ciphertext, self.logged(logger))

    def test_saved_and_updated(self):
        transformer = MagicMock(secret=self.secret, id=self.secret.id)
        transformer.name = self.secret.name
        for receiver in (receivers.secret_saved_receiver, receivers.secret_updated_receiver):
            with patch(f"{RECEIVERS}.logger") as logger:
                receiver(sender=None, secret=transformer, user_profile=self.user_profile)
            self.assertIn(self.secret.name, self.logged(logger))
            self.assertNotIn(self.ciphertext, self.logged(logger))
            self.assertNotIn("encrypted_value", self.logged(logger))

    def test_one_info_line_per_apply(self):
        """Loading, updating and saving a Secret's manifest log at DEBUG; only the model's secret_edited logs at INFO."""
        transformer = MagicMock(secret=self.secret, id=self.secret.id)
        transformer.name = self.secret.name
        capture = WrappedLoggerCapture(self, receivers.logger)
        receivers.secret_initializing_receiver(
            sender=None, secret_name=self.secret.name, user_profile=self.user_profile
        )
        receivers.secret_ready_receiver(sender=None, secret=transformer)
        receivers.secret_edited_receiver(sender=None, secret=self.secret)
        receivers.secret_updated_receiver(sender=None, secret=transformer, user_profile=self.user_profile)
        receivers.secret_saved_receiver(sender=None, secret=transformer, user_profile=self.user_profile)
        info = capture.messages(logging.INFO)
        self.assertEqual(len(info), 1)
        self.assertIn("secret_edited_receiver()", info[0])
        self.assertIn(self.secret.name, info[0])

    def test_messages_keep_the_secret_name_visible(self):
        """Each receiver writes "Secret <name>", never "Secret: <name>", which the log collector would redact (#1135)."""
        transformer = MagicMock(secret=self.secret, id=self.secret.id, user_profile=self.user_profile)
        transformer.name = self.secret.name
        capture = WrappedLoggerCapture(self, receivers.logger)
        receivers.secret_post_save(sender=Secret, instance=self.secret, created=False)
        receivers.secret_post_delete(sender=Secret, instance=self.secret)
        receivers.secret_created_receiver(sender=None, secret=self.secret)
        receivers.secret_edited_receiver(sender=None, secret=self.secret)
        receivers.secret_deleted_receiver(sender=None, secret_id=self.secret.id, secret_name=self.secret.name)
        receivers.secret_ready_receiver(sender=None, secret=transformer)
        receivers.secret_accessed_receiver(sender=None, secret=self.secret, user_profile=self.user_profile)
        receivers.secret_saved_receiver(sender=None, secret=transformer, user_profile=self.user_profile)
        receivers.secret_updated_receiver(sender=None, secret=transformer, user_profile=self.user_profile)
        messages = capture.messages()
        self.assertGreaterEqual(len(messages), 9)
        for message in messages:
            self.assertIsNone(REDACTED_BY_THE_LOG_COLLECTOR.search(message), message)
            self.assertIn(self.secret.name, message)

    def test_saving_a_secret_sends_one_signal(self):
        """Saving a new Secret sends secret_created once, and saving it again sends secret_edited, both logged at INFO."""
        capture = WrappedLoggerCapture(self, receivers.logger)
        self.secret.description = "edited"
        self.secret.save()
        info = capture.messages(logging.INFO)
        edited = [message for message in info if "secret_edited_receiver()" in message]
        self.assertEqual(len(edited), 1)
        self.assertIn(self.secret.name, edited[0])
        self.assertNotIn(self.ciphertext, " ".join(info))
