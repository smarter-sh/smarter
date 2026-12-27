# pylint: disable=wrong-import-position
"""Test creating API keys for users of an account, SmarterAuthToken."""

from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.exceptions import SmarterBusinessRuleViolationError
from smarter.lib import logging

from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)


class TestSmarterAuthToken(TestAccountMixin):
    """
    Test that an API key is created for an admin and for an ordinary user, each with their own profile.

    Without a user profile, a key of an ordinary user is refused. The authentication with a key is tested in the drf
    app.
    """

    def test_create_auth_token(self):
        """Creating a key for an admin returns the key's value."""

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
        """An ordinary user may have a key, which must name their own profile."""
        name = "testToken" + self.hash_suffix
        with self.assertRaises(SmarterBusinessRuleViolationError):
            SmarterAuthToken.objects.create(name=name, user=self.non_admin_user)
        api_key, _ = SmarterAuthToken.objects.create(
            name=name, user=self.non_admin_user, user_profile=self.non_admin_user_profile
        )
        api_key.delete()
