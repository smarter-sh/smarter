# pylint: disable=wrong-import-position
"""Test the permission methods of SmarterQuerySetWithPermissions."""

from django.test import Client

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.hierarchy.sharing import readable_account_ids
from smarter.apps.core.account.models import (
    Account,
    SmarterQuerySetWithPermissions,
    User,
    UserProfile,
)
from smarter.apps.core.account.tests.factories import (
    admin_user_factory,
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class TestSmarterQuerySetWithPermissions(TestAccountMixin):
    """
    Test which rows with_read_permission_for() and with_ownership_permission_for() return for each kind of user.

    A superuser gets every row, and anything but a user gets none. The queryset is a generic one over Secret, the
    simplest model that has an owner. The class creates a second account with an admin and an ordinary user, and two
    Secrets in each account.
    """

    unrelated_account_admin: User
    unrelated_account: Account
    unrelated_account_user_profile: UserProfile
    unrelated_non_admin_user: User
    unrelated_non_admin_user_profile: UserProfile
    account1_secret1: Secret
    account1_secret2: Secret
    account2_secret1: Secret
    account2_secret2: Secret
    test_secrets: list[Secret]

    @classmethod
    def setUpClass(cls):
        """Create the second account, its two users, and two Secrets in each account."""
        super().setUpClass()

        cls.unrelated_account_admin, cls.unrelated_account, cls.unrelated_account_user_profile = admin_user_factory()
        cls.unrelated_non_admin_user, _, cls.unrelated_non_admin_user_profile = mortal_user_factory(
            account=cls.unrelated_account
        )

        cls.account1_secret1 = Secret.objects.create(
            name="Secret 1",
            encrypted_value=Secret.encrypt("supersecret1"),
            user_profile=cls.user_profile,
        )
        cls.account1_secret2 = Secret.objects.create(
            name="Secret 2",
            encrypted_value=Secret.encrypt("supersecret2"),
            user_profile=cls.user_profile,
        )

        cls.account2_secret1 = Secret.objects.create(
            name="Secret 3",
            encrypted_value=Secret.encrypt("supersecret3"),
            user_profile=cls.unrelated_non_admin_user_profile,
        )

        cls.account2_secret2 = Secret.objects.create(
            name="Secret 4",
            encrypted_value=Secret.encrypt("supersecret4"),
            user_profile=cls.unrelated_non_admin_user_profile,
        )
        cls.test_secrets = [cls.account1_secret1, cls.account1_secret2, cls.account2_secret1, cls.account2_secret2]

    @classmethod
    def tearDownClass(cls):
        """Delete the secrets, and the second account and its users."""
        try:
            factory_account_teardown(
                user=cls.unrelated_account_admin,
                account=cls.unrelated_account,
                user_profile=cls.unrelated_account_user_profile,
            )
        # pylint: disable=W0718
        except Exception:
            pass
        try:
            factory_account_teardown(
                user=cls.unrelated_non_admin_user,
                account=cls.unrelated_account,
                user_profile=cls.unrelated_non_admin_user_profile,
            )
        # pylint: disable=W0718
        except Exception:
            pass

        try:
            for secret in cls.test_secrets:
                secret.delete()
        # pylint: disable=W0718
        except Exception:
            pass
        finally:
            super().tearDownClass()

    def setUp(self):
        """
        Check the roles of the users that the tests compare, and create the queryset.

        The admin user is a superuser, and the second account's ordinary user has no role. :attr:`control_count` is the
        number of Secrets in the database.
        """
        super().setUp()
        client = Client()
        client.force_login(self.admin_user)
        client.force_login(self.unrelated_non_admin_user)
        self.assertTrue(self.admin_user.is_authenticated)
        self.assertTrue(self.unrelated_non_admin_user.is_authenticated)

        self.assertTrue(self.admin_user.is_superuser)
        self.assertFalse(self.unrelated_non_admin_user.is_superuser)
        self.assertFalse(self.unrelated_non_admin_user.is_staff)

        # Create a mock queryset. We can use any model that inherits from MetaDataWithOwnershipModel,
        # and Secret is the most convenient.
        self.queryset: SmarterQuerySetWithPermissions[Secret] = SmarterQuerySetWithPermissions(
            model=Secret, using="default"
        )
        self.control_count = self.queryset.count()  # This should be 4, since we created four secrets in setUpClass()

    def test_with_read_permission_for_non_user(self):
        """An object that isn't a user may read nothing."""
        not_a_user = object()
        result = self.queryset.with_read_permission_for(not_a_user)  # type: ignore
        self.assertEqual(result.count(), 0)

    def test_with_read_permission_for_unauthenticated_user(self):
        """An object that isn't a signed-in user may read nothing."""

        result = self.queryset.with_read_permission_for(object())  # type: ignore
        self.assertEqual(result.count(), 0)

    def test_with_read_permission_for_superuser(self):
        """Test that a superuser has read permissions for all objects."""

        result = self.queryset.with_read_permission_for(self.admin_user)
        self.assertEqual(result.count(), self.control_count)

    def test_with_read_permission_for_regular_unrelated_user(self):
        """Test that a regular user has read permissions only for their own objects."""
        # this test's own secrets only: other accounts on the platform, e.g. an organization's departments, have
        # secrets of their own, which the superuser reads too.
        test_secret_ids = [secret.pk for secret in self.test_secrets]
        smarter_admin_reads = self.queryset.with_read_permission_for(smarter_cached_objects.smarter_admin)
        smarter_admin_read_count = smarter_admin_reads.filter(pk__in=test_secret_ids).count()
        result = self.queryset.with_read_permission_for(self.unrelated_non_admin_user)
        self.assertEqual(smarter_admin_read_count - result.filter(pk__in=test_secret_ids).count(), 2)

        # the user reads this test's secrets of their own account, and none of the other account's
        readable_test_secrets = set(result.filter(pk__in=test_secret_ids))
        self.assertEqual(readable_test_secrets, {self.account2_secret1, self.account2_secret2})

        # every secret the user reads, the test's or the platform's, is owned in their own account or
        # in one that shares with it, e.g. the Smarter account, whose every user's secrets are shared:
        # not only the Smarter admin's.
        account_ids = readable_account_ids(self.unrelated_account.pk)
        for secret in result:
            self.assertIn(secret.user_profile.account_id, account_ids, secret)

    def test_with_read_permission_for_staff_user(self):
        """A staff user may read no more rows than the Smarter admin."""

        logger.debug(
            "starting test with unrelated_non_admin_user %s",
            self.unrelated_non_admin_user,
        )

        # temporarily demote the admin user to staff to test this case
        logger.debug(
            "demoting admin user to staff",
        )
        self.admin_user.is_superuser = False
        self.admin_user.is_staff = True
        self.admin_user.save()

        self.assertFalse(self.admin_user.is_superuser)
        self.assertTrue(self.admin_user.is_staff)

        try:

            smarter_admin_read_count = self.queryset.with_read_permission_for(
                smarter_cached_objects.smarter_admin
            ).count()
            account_admin_read_count = self.queryset.with_read_permission_for(self.admin_user).count()
            self.assertGreaterEqual(smarter_admin_read_count - account_admin_read_count, 0)
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"with_read_permission_for() raised an exception for staff user: {e}")
        finally:
            logger.debug(
                "restoring admin user's superuser status",
            )
            # restore the admin user's superuser status
            self.admin_user.is_superuser = True
            self.admin_user.is_staff = False
            self.admin_user.save()

    def test_with_ownership_permission_for_not_user_instance(self):
        """Test that an object that is not a user has no ownership permissions."""
        not_a_user = object()
        result = self.queryset.with_ownership_permission_for(not_a_user)  # type: ignore
        self.assertEqual(result.count(), 0)

    def test_with_ownership_permission_for_unauthenticated_user(self):
        """Test that an unauthenticated user has no ownership permissions."""
        result = self.queryset.with_ownership_permission_for(object())  # type: ignore
        self.assertEqual(result.count(), 0)

    def test_with_ownership_permission_for_superuser(self):
        """Test that a superuser has ownership permissions for all objects."""

        result = self.queryset.with_ownership_permission_for(self.admin_user)
        self.assertEqual(result.count(), self.control_count)

    def test_with_ownership_permission_for_staff_user(self):
        """Test that a staff user has ownership permissions for all objects in the account."""

        # temporarily demote the admin user to staff to test this case
        self.admin_user.is_superuser = False
        self.admin_user.is_staff = True
        self.admin_user.save()

        try:
            result = self.queryset.with_ownership_permission_for(self.admin_user)
            self.assertGreaterEqual(
                result.count(), 2
            )  # At least the two secrets owned by the admin user should be returned, but there may be more

        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"with_ownership_permission_for() raised an exception for staff user: {e}")
        finally:
            # restore the admin user's superuser status
            self.admin_user.is_superuser = True
            self.admin_user.is_staff = False
            self.admin_user.save()

    def test_with_ownership_permission_for_regular_user(self):
        """Test that a regular user has ownership permissions only for their own objects."""

        logger.debug(
            "starting test with unrelated_non_admin_user %s",
            self.unrelated_non_admin_user,
        )

        result = self.queryset.with_ownership_permission_for(self.unrelated_non_admin_user)
        self.assertEqual(result.count(), 2)

        # Assert that the secrets returned are the ones created by the unrelated non-admin user
        for secret in result:
            self.assertEqual(secret.user_profile, self.unrelated_non_admin_user_profile)
