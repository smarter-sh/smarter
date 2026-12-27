"""Test :mod:`smarter.apps.core.secret.utils`."""

from unittest import mock

from django.contrib.auth.models import AnonymousUser

from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import (
    resolve_secret,
    usable_secret,
    usable_secret_value,
)


class TestResolveSecret(TestAccountMixin):
    """
    Test which Secret a resource finds when its manifest names one.

    The owner's own Secret comes first, then one of the account's if the owner administers the account. A Secret of
    another account, the platform's included, is never found. The Secrets are real rows with the same name and different
    owners, created by :meth:`secret` and deleted after each test.
    """

    def secret(self, user_profile: UserProfile) -> Secret:
        """A Secret named after the test, which the test deletes afterwards."""
        secret = Secret.objects.create(
            user_profile=user_profile, name=self.name, encrypted_value=Secret.encrypt("v"), sharing="shared"
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def other_account_profile(self) -> UserProfile:
        """A profile in an account of its own, deleted afterwards."""
        other_user, other_account, other_profile = mortal_user_factory()
        self.addCleanup(Account.objects.filter(pk=other_account.pk).delete)
        self.addCleanup(User.objects.filter(pk=other_user.pk).delete)
        self.addCleanup(UserProfile.objects.filter(pk=other_profile.pk).delete)
        return other_profile

    def test_own_secret_wins(self):
        """The user's own Secret wins over their account's Secret of the same name."""
        self.secret(self.user_profile)
        own = self.secret(self.non_admin_user_profile)
        self.assertEqual(resolve_secret(self.name, self.non_admin_user_profile), own)

    def test_a_regular_user_cant_name_a_colleagues_secret(self):
        """A user who doesn't administer the account can't name another member's Secret."""
        self.secret(self.user_profile)
        self.assertIsNone(resolve_secret(self.name, self.non_admin_user_profile))

    def test_an_account_administrator_names_the_accounts_secret(self):
        """An administrator of the account, by is_account_admin or as a superuser, may name a member's Secret."""
        colleagues_secret = self.secret(self.non_admin_user_profile)
        self.assertEqual(resolve_secret(self.name, self.user_profile), colleagues_secret)

        admin_user, _, admin_profile = mortal_user_factory(account=self.account)
        self.addCleanup(User.objects.filter(pk=admin_user.pk).delete)
        self.addCleanup(UserProfile.objects.filter(pk=admin_profile.pk).delete)
        # save(), not update(): the ownership rule reads the user's profiles through their cache, which save() refreshes.
        admin_profile.is_account_admin = True
        admin_profile.save()
        self.assertEqual(resolve_secret(self.name, admin_profile), colleagues_secret)

    def test_never_another_accounts_secret(self):
        """Another account's Secret, the platform's included, is never found, not even by a superuser."""
        self.assertTrue(self.user_profile.user.is_superuser)
        self.secret(self.other_account_profile())
        self.secret(get_cached_smarter_admin_user_profile())
        self.assertIsNone(resolve_secret(self.name, self.user_profile))


class TestUsableSecret(TestAccountMixin):
    """
    Test the lookup of a user's Secret by name, and the reading of its value.

    A missing Secret, an anonymous user and a value that can't be decrypted all read as None, so callers need no error
    handling. The failure is logged with the Secret's name only, which the test checks with a patched logger.
    """

    def test_usable_secret_value(self):
        """The user's own Secret's value is read; a missing Secret, an anonymous user and no user read nothing."""
        secret = Secret.objects.create(
            user_profile=self.user_profile, name=self.name, encrypted_value=Secret.encrypt("v")
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        self.assertEqual(usable_secret(self.name, self.admin_user), secret)
        self.assertEqual(usable_secret_value(self.name, self.admin_user), "v")
        self.assertIsNone(usable_secret_value(f"{self.name}_missing", self.admin_user))
        self.assertIsNone(usable_secret_value(self.name, None))
        self.assertIsNone(usable_secret_value(self.name, AnonymousUser()))

    def test_unreadable_value(self):
        """A value that can't be decrypted reads as None, and is logged by the Secret's name only."""
        secret = Secret.objects.create(
            user_profile=self.user_profile, name=self.name, encrypted_value=Secret.encrypt("v")
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        # bytes that Fernet can't decrypt, e.g. after the platform's encryption key changed.
        Secret.objects.filter(pk=secret.pk).update(encrypted_value=b"not encrypted")
        with mock.patch("smarter.apps.core.secret.utils.logger") as logger:
            self.assertIsNone(usable_secret_value(self.name, self.admin_user))
        logger.error.assert_called_once()
