"""Test smarter.apps.core.account.caching: the cached lookups of accounts and users, and smarter_cached_objects."""

from unittest.mock import patch

from smarter.apps.core.account import caching
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.models import account_contact as account_contact_module
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

from .factories import (
    mortal_user_factory,
)
from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)


class TestSmarterCachedObjects(SmarterTestBase):
    """Test that smarter_cached_objects returns the expected instances."""

    def test_smarter_account(self):
        self.assertIsInstance(caching.smarter_cached_objects.smarter_account, Account)
        self.assertEqual(caching.smarter_cached_objects.smarter_account.account_number, SMARTER_ACCOUNT_NUMBER)

    def test_smarter_admin(self):
        self.assertIsInstance(caching.smarter_cached_objects.smarter_admin, User)
        self.assertEqual(
            caching.smarter_cached_objects.smarter_admin.username, smarter_settings.platform_admin_username
        )

    def test_smarter_admin_user_profile(self):
        self.assertIsInstance(caching.smarter_cached_objects.smarter_admin_user_profile, UserProfile)
        self.assertEqual(
            caching.smarter_cached_objects.smarter_admin_user_profile.user, caching.smarter_cached_objects.smarter_admin
        )
        self.assertEqual(
            caching.smarter_cached_objects.smarter_admin_user_profile.account,
            caching.smarter_cached_objects.smarter_account,
        )

    def test_admin_user(self):
        """A fresh instance loads the admin user, then re-queries it on the next access."""
        cached_objects = caching.SmarterCachedObjects()
        admin_user = cached_objects.admin_user
        self.assertEqual(admin_user.username, smarter_settings.platform_admin_username)
        self.assertTrue(admin_user.is_superuser)
        self.assertEqual(cached_objects.admin_user, admin_user)

    def test_admin_user_missing_raises(self):
        """The admin user property raises when there is no such superuser."""
        cached_objects = caching.SmarterCachedObjects()
        with patch.object(User.objects, "get", side_effect=User.DoesNotExist):
            with self.assertRaises(SmarterConfigurationError):
                _ = cached_objects.admin_user

    def test_fresh_smarter_admin_user_profile(self):
        """A fresh instance loads the admin user profile, then re-queries it on the next access."""
        cached_objects = caching.SmarterCachedObjects()
        user_profile = cached_objects.smarter_admin_user_profile
        self.assertIsInstance(user_profile, UserProfile)
        self.assertEqual(cached_objects.smarter_admin_user_profile, user_profile)

    def test_smarter_account_missing_raises(self):
        """The smarter account property raises when the account can't be found."""
        cached_objects = caching.SmarterCachedObjects()
        with patch.object(Account, "get_cached_object", return_value=None):
            with self.assertRaises(SmarterConfigurationError):
                _ = cached_objects.smarter_account


class TestGetCachedDefaultAccount(TestAccountMixin):
    """Test that get_cached_default_account returns the expected default account instance and handles errors properly."""

    def test_get_default(self):
        """Test that get_cached_default_account returns the default account instance."""
        account = caching.get_cached_default_account()
        self.assertIsInstance(account, Account)

    def test_no_default_raises(self):
        """Test that get_cached_default_account raises if no default account is configured."""
        account = caching.get_cached_default_account(invalidate=True)
        self.assertIsInstance(account, Account)
        account.is_default_account = False
        account.save()
        try:
            with self.assertRaises(SmarterConfigurationError):
                caching.get_cached_default_account(invalidate=True)
        finally:
            # restore the default account for other tests, even if the assertion fails
            account.is_default_account = True
            account.save()

        account_invalidated = caching.get_cached_default_account(invalidate=True)
        self.assertEqual(account, account_invalidated)

        # test that subsequent calls return the cached account without hitting the database
        account_cached = caching.get_cached_default_account()
        self.assertEqual(account, account_cached)

        account_cached = caching.get_cached_default_account()
        self.assertEqual(account, account_cached)


class TestGetCachedAccountForUser(TestAccountMixin):
    """Test that get_cached_account_for_user returns the expected account for a given user and handles edge cases."""

    def test_get_account_for_user(self):
        account = caching.get_cached_account_for_user(user=self.admin_user, invalidate=True)
        self.assertIsInstance(account, Account)
        self.assertEqual(account, self.account)

        account = caching.get_cached_account_for_user(user=self.admin_user)
        self.assertIsInstance(account, Account)
        self.assertEqual(account, self.account)

    def test_invalid_user_type(self):
        with self.assertRaises(Account.DoesNotExist):
            caching.get_cached_account_for_user(user=object())  # type: ignore

    def test_smarter_admin_gets_smarter_account(self):
        account = caching.get_cached_account_for_user(user=caching.smarter_cached_objects.smarter_admin)
        self.assertEqual(account, caching.smarter_cached_objects.smarter_account)

    def test_unsaved_user_raises(self):
        with self.assertRaises(Account.DoesNotExist):
            caching.get_cached_account_for_user(user=User(username=f"unsaved_{self.hash_suffix}"))

    def test_user_without_profile_raises(self):
        user = User.objects.create(username=f"no_profile_{self.hash_suffix}")
        self.addCleanup(user.delete)
        with self.assertRaises(Account.DoesNotExist):
            caching.get_cached_account_for_user(user=user, invalidate=True)


class TestGetCachedUserForUserId(TestAccountMixin):
    """Test that get_cached_user_for_user_id returns the expected user for a given user ID and handles edge cases."""

    def test_get_user(self):
        user = caching.get_cached_user_for_user_id(user_id=self.non_admin_user.id, invalidate=True)  # type: ignore
        self.assertEqual(user, self.non_admin_user)

        user = caching.get_cached_user_for_user_id(user_id=self.non_admin_user.id)  # type: ignore
        self.assertEqual(user, self.non_admin_user)

    def test_user_not_found(self):
        with self.assertRaises(User.DoesNotExist):
            caching.get_cached_user_for_user_id(user_id=999999)


class TestGetCachedUserForUsername(TestAccountMixin):
    """Test that get_cached_user_for_username returns the expected user for a given username and handles edge cases."""

    def test_get_user(self):
        username = self.non_admin_user.username
        user = caching.get_cached_user_for_username(username=username, invalidate=True)
        self.assertEqual(user, self.non_admin_user)

        user = caching.get_cached_user_for_username(username=username)
        self.assertEqual(user, self.non_admin_user)

    def test_user_not_found(self):
        with self.assertRaises(User.DoesNotExist):
            caching.get_cached_user_for_username(username="notfound")

    def test_smarter_admin(self):
        user = caching.get_cached_user_for_username(username=smarter_settings.platform_admin_username)
        self.assertEqual(user, caching.smarter_cached_objects.admin_user)


class TestGetCachedAdminUserForAccount(TestAccountMixin):
    """Test that get_cached_admin_user_for_account returns the expected admin user for a given account and handles edge cases."""

    def test_get_admin_user(self):
        admin = caching.get_cached_admin_user_for_account(account=self.account, invalidate=True)
        self.assertEqual(admin, self.admin_user)

        admin = caching.get_cached_admin_user_for_account(account=self.account)
        self.assertEqual(admin, self.admin_user)

    def test_missing_account_raises(self):
        with self.assertRaises(User.DoesNotExist):
            caching.get_cached_admin_user_for_account(account=None)  # type: ignore

    def test_creates_a_quiet_test_admin_for_a_test_account(self):
        """A test account without an admin, e.g. the end-to-end tests', gets a test admin, whose welcome email is quiet."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(account.delete)
        self.addCleanup(user.delete)
        admin_username = f"{account.account_number}-admin"
        self.addCleanup(User.objects.filter(username=admin_username).delete)
        self.addCleanup(AccountContact.objects.filter(account=account).delete)

        with patch.object(account_contact_module, "infrastructure") as infrastructure:
            admin = caching.get_cached_admin_user_for_account(account=account, invalidate=True)

        self.assertEqual(admin.username, admin_username)
        admin_profile = UserProfile.objects.get(user=admin, account=account)
        self.assertTrue(admin_profile.is_test)
        contact = AccountContact.objects.get(account=account, email=admin.email)
        self.assertTrue(contact.is_test)
        send_email = infrastructure.email.send_email
        send_email.assert_called()
        for call in send_email.call_args_list:
            self.assertTrue(call.kwargs["quiet"])

    def test_creates_a_real_admin_for_a_real_account(self):
        """An account with a real profile and no admin gets a real admin, which isn't a test profile."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(account.delete)
        self.addCleanup(user.delete)
        UserProfile.objects.filter(pk=user_profile.pk).update(is_test=False)
        admin_username = f"{account.account_number}-admin"
        self.addCleanup(User.objects.filter(username=admin_username).delete)
        self.addCleanup(AccountContact.objects.filter(account=account).delete)

        with patch.object(account_contact_module, "infrastructure"):
            admin = caching.get_cached_admin_user_for_account(account=account, invalidate=True)

        admin_profile = UserProfile.objects.get(user=admin, account=account)
        self.assertFalse(admin_profile.is_test)
        # the administrator of this account only, never a superuser or a staff user.
        self.assertTrue(admin_profile.is_account_admin)
        self.assertFalse(admin.is_superuser)
        self.assertFalse(admin.is_staff)

    def test_finds_an_account_admin(self):
        """An account whose administrator is an account admin, not staff, gets that user, not a new superuser."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(account.delete)
        self.addCleanup(user.delete)
        UserProfile.objects.filter(pk=user_profile.pk).update(is_account_admin=True)
        admin_username = f"{account.account_number}-admin"

        admin = caching.get_cached_admin_user_for_account(account=account, invalidate=True)

        self.assertEqual(admin, user)
        self.assertFalse(User.objects.filter(username=admin_username).exists())


class TestCachingBranches(TestAccountMixin):
    """Test the fallback and error branches of the cached lookups."""

    def test_multiple_default_accounts_raise(self):
        with patch.object(Account.objects, "get", side_effect=Account.MultipleObjectsReturned):
            with self.assertRaises(SmarterConfigurationError):
                caching.get_cached_default_account(invalidate=True)
        caching.get_cached_default_account(invalidate=True)

    def test_admin_user_for_an_unknown_account_number(self):
        account = Account(account_number="0000-0000-0000")
        with self.assertRaises(Account.DoesNotExist):
            caching.get_cached_admin_user_for_account(invalidate=True, account=account)

    def test_account_for_a_user_of_the_default_account(self):
        default_account = caching.get_cached_default_account()
        user = User.objects.create(username=f"test_default_account_user_{self.hash_suffix}")
        self.addCleanup(user.delete)
        profile = UserProfile.objects.create(user=user, account=default_account)
        self.addCleanup(UserProfile.objects.filter(pk=profile.pk).delete)
        self.assertEqual(caching.get_cached_account_for_user(invalidate=True, user=user), default_account)

    def test_account_for_a_user_with_an_unexpected_profile(self):
        user = User.objects.create(username=f"test_unexpected_profile_user_{self.hash_suffix}")
        self.addCleanup(user.delete)
        with patch.object(UserProfile.objects, "filter", return_value=["not a user profile"]):
            with self.assertRaises(SmarterConfigurationError):
                caching.get_cached_account_for_user(invalidate=True, user=user)
