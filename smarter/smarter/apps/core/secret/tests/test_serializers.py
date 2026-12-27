"""Test the secret app's serializers."""

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.serializers import SecretSerializer
from smarter.lib import logging

from .factories import (
    factory_secret_teardown,
    secret_factory,
)

logger = logging.getSmarterLogger(__name__)


class TestSerializers(TestAccountMixin):
    """
    Test that SecretSerializer serializes a saved Secret.

    The class creates one Secret of the account's admin, which its test shares. That the serialized data never holds the
    value is tested with the contract's model, in ``smarter.apps.core.secret.contract.tests``.
    """

    secret: Secret

    @classmethod
    def setUpClass(cls):
        """Create the Secret."""
        super().setUpClass()
        logger.debug("called.")
        cls.secret = secret_factory(user_profile=cls.user_profile, name=cls.name, description="test", value="test")

    @classmethod
    def tearDownClass(cls):
        """Delete the Secret, ignoring any error."""
        logger.debug("called.")
        try:
            factory_secret_teardown(secret=cls.secret)
        # pylint: disable=W0718
        except Exception:
            pass
        finally:
            super().tearDownClass()

    def test_secret_serializer(self):
        """A Secret is serialized to a dict."""
        serializer = SecretSerializer(self.secret)
        data = serializer.data
        self.assertIsInstance(data, dict)
