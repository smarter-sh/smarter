# pylint: disable=wrong-import-position
"""Test the UserProfile model, which connects a user to an account."""

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.db.models import Count
from django.db.utils import IntegrityError
from django.test.utils import CaptureQueriesContext

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import Account, AccountContact
from smarter.apps.core.account.models.user_profile import (
    SmarterBaseModelManager,
    SmarterBaseQuerySetWithPermissions,
    UserProfile,
    user_administers_account,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class TestUserProfile(TestAccountMixin):
    """
    Test a UserProfile's cached lookups, its account administrators, its contacts and its permission querysets.

    The profiles are those of the test account's admin and non-admin users. The model's other tests are in the classes
    that follow, and its language and multiple accounts in ``account/tests/test_user_profile.py``.
    """

    def test_dunders(self):
        """Printing a user, an account or a profile raises no error."""

        print(self.admin_user)
        print(self.account)
        print(self.user_profile)
        print(self.non_admin_user)
        print(self.non_admin_user_profile)

    def test_cached_user(self):
        """``cached_user`` returns the profile's user."""

        self.assertEqual(self.user_profile.cached_user, self.user_profile.user)

    def test_cached_account(self):
        """``cached_account`` returns the profile's account."""
        self.assertEqual(self.user_profile.cached_account, self.account)

    def test_cached_user_and_account_read_the_cache(self):
        """A profile whose user and account are not loaded reads them from the cache, without a query."""
        UserProfile.get_cached_object(pk=self.user_profile.pk).cached_user  # warm the caches
        self.user_profile.cached_account  # pylint: disable=pointless-statement
        profile = UserProfile.objects.get(pk=self.user_profile.pk)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(profile.cached_user.pk, self.user_profile.user.pk)
            self.assertEqual(profile.cached_account.pk, self.account.pk)
        self.assertEqual(len(ctx.captured_queries), 0, [q["sql"] for q in ctx.captured_queries])

    def test_add_to_account_contacts(self):
        """``add_to_account_contacts()`` creates the user's contact in the account."""

        self.non_admin_user_profile.add_to_account_contacts()

        try:
            AccountContact.objects.get(
                account=self.account,
                email=self.non_admin_user_profile.user.email,
            )
        except AccountContact.DoesNotExist:
            self.fail("UserProfile was not added to AccountContact as expected.")

    def test_save(self):
        """A valid profile is saved without an error."""

        self.user_profile.save()

    def test_administers_account(self):
        """A superuser, a staff user, or the profile's own is_account_admin administers its account."""
        member = self.non_admin_user_profile
        self.assertTrue(self.user_profile.administers_account)
        self.assertFalse(member.administers_account)

        UserProfile.objects.filter(pk=member.pk).update(is_account_admin=True)
        self.addCleanup(UserProfile.objects.filter(pk=member.pk).update, is_account_admin=False)
        member = UserProfile.objects.get(pk=member.pk)
        self.assertTrue(member.administers_account)
        self.assertFalse(member.user.is_staff)

    def test_user_administers_account(self):
        """Only the user's own profile counts, and anything but a User administers nothing."""
        member = UserProfile.objects.get(pk=self.non_admin_user_profile.pk)
        member.is_account_admin = True
        self.assertTrue(user_administers_account(self.non_admin_user, member))
        # another user's profile, even one that administers the account, doesn't make this user an administrator.
        other_user = User(pk=self.non_admin_user.pk + 100000, username="someone_else")
        self.assertFalse(user_administers_account(other_user, member))
        self.assertFalse(user_administers_account(self.non_admin_user, None))
        self.assertFalse(user_administers_account(None, member))
        self.assertTrue(user_administers_account(self.admin_user, None))

    def test_staff_administer_only_their_own_accounts(self):
        """A staff user administers an account through their own profile in it, and no account without one."""
        staff = User.objects.create(username=f"test_staff_{self.hash_suffix}", is_staff=True)
        self.addCleanup(staff.delete)
        own = UserProfile.objects.create(user=staff, account=self.account, name=f"test_staff_{self.hash_suffix}")
        self.assertTrue(user_administers_account(staff, own))
        # no profile in the account, or another user's profile there: staff of one account have no say in another.
        self.assertFalse(user_administers_account(staff, None))
        self.assertFalse(user_administers_account(staff, self.non_admin_user_profile))

    def test_admin_for_an_empty_account_is_its_own(self):
        """An account without members gets an administrator of its own, never the platform's admin."""
        account = Account.objects.create(name=f"test_empty_{self.hash_suffix}", company_name="Empty")
        self.addCleanup(Account.objects.filter(pk=account.pk).delete)

        admin_user = UserProfile.admin_for_account(account)

        self.addCleanup(User.objects.filter(pk=admin_user.pk).delete)
        self.assertNotEqual(admin_user, smarter_cached_objects.admin_user)
        self.assertFalse(UserProfile.objects.filter(user=smarter_cached_objects.admin_user, account=account).exists())
        self.assertTrue(UserProfile.objects.get(user=admin_user, account=account).is_account_admin)
        self.assertFalse(admin_user.is_superuser)

    def test_admin_for_account(self):
        """``admin_for_account()`` returns the account's administrator."""
        admin_user = self.user_profile.admin_for_account(self.account)
        self.assertEqual(admin_user, self.admin_user)

    def test_get_cached_object(self):
        """``get_cached_object()`` finds a profile by pk, name, user, username or account, also from the cache."""
        # Test retrieval by pk
        cached_by_pk = self.user_profile.get_cached_object(pk=self.user_profile.pk, invalidate=True)
        self.assertEqual(cached_by_pk, self.user_profile)
        cached_by_pk = self.user_profile.get_cached_object(pk=self.user_profile.pk)
        self.assertEqual(cached_by_pk, self.user_profile)

        # Test retrieval by name
        cached_by_name = self.user_profile.get_cached_object(name=self.user_profile.name, invalidate=True)
        self.assertEqual(cached_by_name, self.user_profile)
        cached_by_name = self.user_profile.get_cached_object(name=self.user_profile.name)
        self.assertEqual(cached_by_name, self.user_profile)

        # Test retrieval by user
        cached_by_user = self.user_profile.get_cached_object(user=self.user_profile.user, invalidate=True)
        self.assertEqual(cached_by_user, self.user_profile)
        cached_by_user = self.user_profile.get_cached_object(user=self.user_profile.user)
        self.assertEqual(cached_by_user, self.user_profile)

        # Test retrieval by username
        cached_by_username = self.user_profile.get_cached_object(
            username=self.user_profile.user.username, invalidate=True
        )
        self.assertEqual(cached_by_username, self.user_profile)
        cached_by_username = self.user_profile.get_cached_object(username=self.user_profile.user.username)
        self.assertEqual(cached_by_username, self.user_profile)

        # Test retrieval by account
        cached_by_account = self.user_profile.get_cached_object(account=self.account, invalidate=True)
        self.assertEqual(cached_by_account, self.user_profile)
        cached_by_account = self.user_profile.get_cached_object(account=self.account)
        self.assertEqual(cached_by_account, self.user_profile)

    def test_str(self):
        """``str()`` of a profile isn't empty."""
        self.assertIsInstance(str(self.user_profile), str)
        self.assertGreater(len(str(self.user_profile)), 0)

    def test_str_masks_the_email(self):
        """The string form is written to logs, so the user's email is masked, keeping its domain."""
        email = self.user_profile.user.email
        self.assertTrue(email)
        self.assertNotIn(email, str(self.user_profile))
        self.assertIn("@" + email.partition("@")[2], str(self.user_profile))

    def test_str_identifies_the_row_and_masks_the_company_name(self):
        """The string form starts with the pk, and masks the company name."""
        company_name = self.user_profile.account.company_name
        self.assertTrue(company_name)
        masked = self.user_profile.mask_string(company_name)
        self.assertTrue(str(self.user_profile).startswith(f"pk={self.user_profile.pk} {masked}-"))
        self.assertNotIn(company_name, str(self.user_profile))

    def test_repr(self):
        """``repr()`` of a profile identifies its row, user and account."""
        self.assertEqual(
            repr(self.user_profile),
            f"<UserProfile pk={self.user_profile.pk} user_id={self.user_profile.user_id} "  # type: ignore[attr-defined]
            f"account_id={self.user_profile.account_id}>",  # type: ignore[attr-defined]
        )

    def test_queryset_with_read_permission_for_superuser(self):
        qs: SmarterBaseQuerySetWithPermissions[UserProfile] = SmarterBaseQuerySetWithPermissions(UserProfile)
        result = qs.with_read_permission_for(self.admin_user)
        assert hasattr(result, "all")  # Should return a queryset

    def test_queryset_with_ownership_permission_for_superuser(self):
        qs: SmarterBaseQuerySetWithPermissions[UserProfile] = SmarterBaseQuerySetWithPermissions(UserProfile)
        result = qs.with_ownership_permission_for(self.admin_user)
        assert hasattr(result, "all")

    def test_queryset_with_ownership_permission_for_non_user(self):
        qs: SmarterBaseQuerySetWithPermissions[UserProfile] = SmarterBaseQuerySetWithPermissions(UserProfile)
        result = qs.with_ownership_permission_for(object())  # type: ignore[arg-type]  # a wrong type, which must be refused
        assert hasattr(result, "none")

    def test_manager_returns_custom_queryset(self):
        manager: SmarterBaseModelManager[UserProfile] = SmarterBaseModelManager()
        qs = manager.get_queryset()
        assert isinstance(qs, SmarterBaseQuerySetWithPermissions)

    def test_manager_filter_methods(self):

        manager: SmarterBaseModelManager[UserProfile] = SmarterBaseModelManager()

        manager.filter()
        manager.exclude()
        manager.none()
        manager.complex_filter({})
        manager.union()
        manager.intersection()
        manager.difference()
        manager.select_for_update()
        manager.select_related()
        manager.prefetch_related()
        manager.order_by()
        manager.distinct()

        Account.objects.annotate(num_contacts=Count("contacts"))
        UserProfile.objects.filter(account=self.account).alias(num_contacts=Count("account__contacts")).filter(
            num_contacts__gt=0
        )

    def test_manager_permission_methods(self):
        manager: SmarterBaseModelManager[UserProfile] = SmarterBaseModelManager()
        manager.with_read_permission_for(self.admin_user)
        manager.with_ownership_permission_for(self.admin_user)

    def test_userprofile_save_missing_fields(self):
        up = UserProfile()
        with pytest.raises((SmarterValueError, UserProfile.user.RelatedObjectDoesNotExist)):
            up.save()

    def test_get_cached_object_errors(self):
        # username not found
        with pytest.raises(User.DoesNotExist):
            UserProfile.get_cached_object(username="notarealuser123")

    def test_get_cached_objects_for_user(self):
        qs = UserProfile.get_cached_objects(user=self.admin_user)
        assert hasattr(qs, "filter")

    def test_get_cached_objects_filters(self):
        """The filters apply with a user and without one."""
        profiles = UserProfile.get_cached_objects(account=self.account)
        self.assertIn(self.user_profile, profiles)
        self.assertEqual(set(profiles.values_list("account_id", flat=True)), {self.account.pk})
        user = self.admin_user
        self.assertEqual(list(UserProfile.get_cached_objects(user=user, account=self.account)), [self.user_profile])
        self.assertEqual(list(UserProfile.get_cached_objects(invalidate=True, user=user, pk=0)), [])

    def test_str_repr_edge_cases(self):
        up = UserProfile(user=None, account=None)
        assert "NoUser" in str(up) or "NoAccount" in str(up)
        assert isinstance(repr(up), str)

    def test_module_exports(self):
        # pylint: disable=C0415
        from smarter.apps.core.account.models import user_profile

        assert "UserProfile" in user_profile.__all__
        assert "SmarterBaseModelManager" in user_profile.__all__
        assert "SmarterBaseQuerySetWithPermissions" in user_profile.__all__


class TestUserProfileCoverageGaps(TestAccountMixin):
    """
    Test that a saved profile can't be given another user or another account.

    ``save()`` raises an error before it writes anything. The test changes copies of the non-admin user's profile.
    """

    def test_userprofile_save_change_user_or_account(self):

        # Save a valid profile. should not raise an error
        user_profile = self.non_admin_user_profile
        user_profile.save()

        other_account = Account.objects.create(company_name="Other account", phone_number="1", address1="1")
        self.addCleanup(other_account.delete)
        other_user = User.objects.create_user(f"other_{self.hash_suffix}")
        self.addCleanup(other_user.delete)
        for field, value in (("user", other_user), ("account", other_account)):
            with self.subTest(field=field):
                changed_profile = UserProfile.objects.get(pk=user_profile.pk)
                setattr(changed_profile, field, value)
                with pytest.raises(SmarterValueError):
                    changed_profile.save()
                saved_profile = UserProfile.objects.get(pk=user_profile.pk)
                self.assertEqual(saved_profile.user, self.non_admin_user)
                self.assertEqual(saved_profile.account, self.account)


class TestUserProfileCoverageGaps2(TestAccountMixin):
    """
    Test add_to_account_contacts() for a primary contact, and admin_for_account() for an account without users.

    The second creates an administrator for the account. The test creates an empty account rather than removing the
    users of the shared one.
    """

    def test_add_to_account_contacts_primary_flag(self):
        # Should update is_primary if needed
        self.user_profile.add_to_account_contacts(is_primary=True)
        contact = AccountContact.objects.get(account=self.account, email=self.admin_user.email)
        assert contact.is_primary is True

    def test_admin_for_account_creates_admin(self):
        # an account without users forces the creation of its admin. A new account is used,
        # rather than removing the users of an existing one.
        account = Account.objects.create(
            name=f"test_account_no_users_{self.hash_suffix}",
            company_name=f"TestAccount_NoUsers_{self.hash_suffix}",
            is_default_account=False,
        )
        self.addCleanup(account.delete)
        self.addCleanup(UserProfile.objects.filter(account=account).delete)
        self.assertFalse(UserProfile.objects.filter(account=account).exists())
        user = UserProfile.admin_for_account(account)
        assert isinstance(user, User)
        self.assertTrue(UserProfile.objects.filter(account=account, user=user).exists())


class TestUserProfileCoverageGaps3(TestAccountMixin):
    """
    Test get_cached_object() for a user who has a profile in each of two accounts.

    Without an account, the newest profile is returned. A second profile in the same account is an IntegrityError. The
    test gives the admin user a profile in the Smarter account, and refreshes the cache after deleting it, so that later
    tests don't read it.
    """

    def test_get_cached_object_multiple_objects(self):
        # Create a duplicate UserProfile for same user (should trigger MultipleObjectsReturned)

        with self.assertRaises(IntegrityError):
            UserProfile.objects.create(user=self.admin_user, account=self.account)

        # should work
        user_profile = UserProfile.objects.create(user=self.admin_user, account=smarter_cached_objects.smarter_account)

        # invalidate cache and ensure it does not raise an error. With several, the newest is returned.
        result = UserProfile.get_cached_object(user=self.admin_user, invalidate=True)
        self.assertIsInstance(result, UserProfile)
        self.assertEqual(result.user, self.admin_user)
        self.assertEqual(result.account, user_profile.account)

        # subsequent call should hit cache and not raise error
        result = UserProfile.get_cached_object(user=self.admin_user)
        self.assertIsInstance(result, UserProfile)
        self.assertEqual(result.user, self.admin_user)
        self.assertEqual(result.account, user_profile.account)

        # with the account, it is the user's profile in that account.
        result = UserProfile.get_cached_object(user=self.admin_user, account=self.account, invalidate=True)
        self.assertEqual(result.account, self.account)

        try:
            user_profile.delete()
        # pylint: disable=broad-except
        except Exception:
            self.fail("could not delete new user_profile")
        # the cache would otherwise return the deleted profile to later tests.
        UserProfile.get_cached_object(user=self.admin_user, invalidate=True)
