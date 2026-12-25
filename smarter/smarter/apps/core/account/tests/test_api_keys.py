# pylint: disable=wrong-import-position
"""Test SmarterAuthToken."""

from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.exceptions import SmarterBusinessRuleViolationError
from smarter.lib import logging

from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)


class TestSmarterAuthToken(TestAccountMixin):
    """Test SmarterAuthToken."""

    def test_create_auth_token(self):
        """Test create auth token."""

        token_record, token_key = SmarterAuthToken.objects.create(  # type: ignore[call-arg]
            user_profile=self.user_profile,
            user=self.admin_user,
            name="testToken" + self.hash_suffix,
            description="testToken" + self.hash_suffix,
        )

        logger.debug("Created record with pk: %s", token_record.pk)

        # validate that token_key is not None
        self.assertIsNotNone(token_key)
        token_record.delete()

    def test_create_auth_token_non_admin_user(self):
        """A user who administers nothing may have a key, which needs their own profile."""
        name = "testToken" + self.hash_suffix
        with self.assertRaises(SmarterBusinessRuleViolationError):
            SmarterAuthToken.objects.create(name=name, user=self.non_admin_user)
        api_key, _ = SmarterAuthToken.objects.create(
            name=name, user=self.non_admin_user, user_profile=self.non_admin_user_profile
        )
        api_key.delete()
