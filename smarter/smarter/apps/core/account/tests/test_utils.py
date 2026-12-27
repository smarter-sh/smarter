"""
Test the functions that find an account's members and administrators, and the account of a url.

They are in :mod:`smarter.apps.core.account.membership.members`.
"""

from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.membership import members as accounts
from smarter.apps.core.account.models import User, UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

from .factories import (
    platform_staff_profile_factory,
)
from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)


class TestAccountNumberFromUrl(SmarterTestBase):
    """
    Test that account_number_from_url() finds the account number in an LLMClient's host name.

    A url without an account number, or no url, returns None.
    """

    def test_valid_url(self):
        url = "https://hr.3141-5926-5359.alpha.api.example.com/"
        acct = accounts.account_number_from_url(url=url)
        self.assertEqual(acct, "3141-5926-5359")

    def test_invalid_url(self):
        url = "https://noaccount.example.com/"
        self.assertIsNone(accounts.account_number_from_url(url=url))

    def test_none_url(self):
        self.assertIsNone(accounts.account_number_from_url(url=None))

    def test_the_url_is_the_first_positional_argument(self):
        """Callers pass the url by position, which once set ``invalidate`` instead and always returned None."""
        self.assertEqual(
            accounts.account_number_from_url("https://hr.3141-5926-5359.alpha.api.example.com/"), "3141-5926-5359"
        )


class TestGetUsersForAccount(TestAccountMixin):
    """
    Test that get_users_for_account() returns the users who have a profile in an account.

    The test account has two. A missing account is a SmarterValueError.
    """

    def test_get_users(self):
        users = accounts.get_users_for_account(self.account)
        logger.debug("got users: %s", users)
        self.assertIn(self.admin_user, users)
        self.assertIn(self.non_admin_user, users)
        self.assertEqual(len(users), 2)

    def test_account_required(self):
        with self.assertRaises(SmarterValueError):
            accounts.get_users_for_account(None)  # type: ignore


class TestGetUserProfilesForAccount(TestAccountMixin):
    """
    Test that get_user_profiles_for_account() returns every profile of an account.

    The test account has two. A missing account is a SmarterValueError.
    """

    def test_get_profiles(self):
        profiles = accounts.get_user_profiles_for_account(self.account)
        self.assertIn(self.user_profile, profiles)
        self.assertIn(self.non_admin_user_profile, profiles)
        self.assertEqual(len(profiles), 2)

    def test_account_required(self):
        with self.assertRaises(SmarterValueError):
            accounts.get_user_profiles_for_account(None)  # type: ignore


class TestValidResourceOwnersForUser(TestAccountMixin):
    """
    Test that valid_resource_owners_for_user() returns the user's profile and the Smarter admin's.

    Without a user, the Smarter admin's is the only one.
    """

    def test_no_user_profile(self):
        owners = accounts.valid_resource_owners_for_user(None)
        self.assertEqual(owners, [smarter_cached_objects.smarter_admin_user_profile])

    def test_user_profile(self):
        owners = accounts.valid_resource_owners_for_user(self.non_admin_user_profile)
        self.assertIn(self.non_admin_user_profile, owners)
        self.assertIn(smarter_cached_objects.smarter_admin_user_profile, owners)


class TestAccountUtilsBranches(TestAccountMixin):
    """
    Test two less common cases of the membership functions.

    A url that isn't a string has no account number. If the lookup of the account's admin returns a user profile instead
    of a user, which the test patches it to do, the profile is one of the valid owners.
    """

    def test_account_number_from_url(self):
        self.assertIsNone(accounts.account_number_from_url(url=12345))  # type: ignore[arg-type]
        url = "https://hr.3141-5926-5359.alpha.api.example.com/"
        self.assertEqual(accounts.account_number_from_url(url=url, invalidate=True), "3141-5926-5359")

    def test_valid_resource_owners_include_an_account_admin_profile(self):
        admin_profile = UserProfile(user=self.admin_user, account=self.account)
        with patch.object(accounts, "get_cached_admin_user_for_account", return_value=admin_profile):
            owners = accounts.valid_resource_owners_for_user(self.non_admin_user_profile)
        self.assertEqual(owners[:2], [self.non_admin_user_profile, admin_profile])


class TestIsPlatformStaff(TestAccountMixin):
    """
    Test is_platform_staff(), which is true for the active staff users of the Smarter account only.

    Staff and superusers of another account aren't platform staff. A user who signs up joins the Smarter account, but
    isn't staff. The tests give users a profile in the Smarter account and delete it afterwards.
    """

    def test_smarter_admin(self):
        self.assertTrue(accounts.is_platform_staff(smarter_cached_objects.smarter_admin))

    def test_admin_of_another_account(self):
        """A staff user and superuser of another account isn't platform staff."""
        self.assertTrue(self.admin_user.is_staff)
        self.assertFalse(accounts.is_platform_staff(self.admin_user))

    def test_staff_with_a_smarter_account_profile(self):
        profile = platform_staff_profile_factory(self.admin_user)
        try:
            self.assertTrue(accounts.is_platform_staff(self.admin_user))
            User.objects.filter(pk=self.admin_user.pk).update(is_active=False)
            self.admin_user.refresh_from_db()
            self.assertFalse(accounts.is_platform_staff(self.admin_user))
        finally:
            User.objects.filter(pk=self.admin_user.pk).update(is_active=True)
            self.admin_user.refresh_from_db()
            profile.delete()

    def test_user_who_signed_up(self):
        """A user who signed up joins the Smarter account, but not as staff."""
        profile = platform_staff_profile_factory(self.non_admin_user)
        try:
            self.assertFalse(accounts.is_platform_staff(self.non_admin_user))
        finally:
            profile.delete()

    def test_not_a_user(self):
        for value in (None, AnonymousUser(), "admin"):
            with self.subTest(value=value):
                self.assertFalse(accounts.is_platform_staff(value))


class TestSetAccountAdmin(TestAccountMixin):
    """
    Test set_account_admin(), which gives a user the account admin role and sends ``account_admin_granted``.

    The signal is sent only when the role changes, and is patched. :meth:`setUp` creates a user with a profile in the
    test account.
    """

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(username=f"test_set_admin_{self.hash_suffix}", password="12345")
        self.addCleanup(self.user.delete)
        self.user_profile = UserProfile.objects.create(name=self.user.username, user=self.user, account=self.account)

    def test_grants_once(self):
        with patch.object(accounts, "account_admin_granted") as granted:
            accounts.set_account_admin(self.user_profile)
            accounts.set_account_admin(self.user_profile)
        self.user_profile.refresh_from_db()
        self.assertTrue(self.user_profile.is_account_admin)
        granted.send.assert_called_once_with(sender=UserProfile, user_profile=self.user_profile)

    def test_false_changes_nothing(self):
        with patch.object(accounts, "account_admin_granted") as granted:
            accounts.set_account_admin(self.user_profile, is_account_admin=False)
        self.user_profile.refresh_from_db()
        self.assertFalse(self.user_profile.is_account_admin)
        granted.send.assert_not_called()
