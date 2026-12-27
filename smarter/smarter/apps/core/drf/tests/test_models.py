"""Test who may have an API key and what the key may do, :mod:`smarter.apps.core.drf.models`."""

from datetime import datetime, timedelta
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.account.tests.factories import (
    admin_user_factory,
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.drf.models import LAST_USED_RESOLUTION, SmarterAuthToken
from smarter.common.exceptions import SmarterBusinessRuleViolationError
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

logger = logging.getSmarterLogger(__name__)


class TestSmarterAuthTokenModels(SmarterTestBase):
    """
    Test the rules of an API key: its owner, name, activation, use, resource scope and allowed networks.

    An API key is the password of a program, and acts as its owner in one of the owner's accounts. Anyone may have one,
    but a key can't act in an account that its owner doesn't belong to, and a student has one active key per course. A
    key may be limited to one resource or to certain networks, and a clone has the same limits as its original.
    ``last_used_at`` is written only if the stored time is older than :data:`LAST_USED_RESOLUTION`, so that not every
    request writes to the database.

    :meth:`setUp` creates an account, an admin and an active key. The tests of ``last_used_at`` patch the clock and
    ``save()``.
    """

    def setUp(self):
        super().setUp()
        self.admin_user, self.account, self.user_profile = admin_user_factory()
        self.auth_token: SmarterAuthToken
        self.token_key: str
        self.auth_token, self.token_key = SmarterAuthToken.objects.create(  # type: ignore
            user_profile=self.user_profile,
            user=self.admin_user,
            name=self.admin_user.username,
            description=self.admin_user.username,
        )

    def tearDown(self) -> None:
        try:
            self.auth_token.delete()
        except SmarterAuthToken.DoesNotExist:
            pass
        factory_account_teardown(user=self.admin_user, account=self.account, user_profile=self.user_profile)

        super().tearDownClass()

    def test_any_user_may_have_a_key(self):
        """A user who administers nothing may have a key, but only with a profile of their own."""
        user, _, user_profile = mortal_user_factory(account=self.account)
        self.addCleanup(user.delete)
        api_key, _ = SmarterAuthToken.objects.create(user=user, user_profile=user_profile, name="mortal_key")
        self.assertTrue(api_key.is_active)
        with self.assertRaisesRegex(SmarterBusinessRuleViolationError, "not another user's"):
            SmarterAuthToken.objects.create(user=user, user_profile=self.user_profile, name="mortal_key_2")
        with self.assertRaisesRegex(SmarterBusinessRuleViolationError, "needs its owner's profile"):
            SmarterAuthToken.objects.create(user=user, name="mortal_key_3")

    def test_a_student_has_one_active_key(self):
        """A student's key that becomes active deletes their others in the course, but not in other accounts."""
        course = Account.objects.create(company_name=f"test_course_{self.hash_suffix}", has_students=True)
        self.addCleanup(course.delete)
        user, _, other_profile = mortal_user_factory(account=self.account)
        self.addCleanup(user.delete)
        student = UserProfile.objects.create(user=user, account=course, name=user.username)
        classmate, _, classmate_profile = mortal_user_factory(account=course)
        self.addCleanup(classmate.delete)

        def issue(profile, name, **kwargs):
            api_key, _ = SmarterAuthToken.objects.create(user=profile.user, user_profile=profile, name=name, **kwargs)
            return api_key

        def names():
            return set(SmarterAuthToken.objects.filter(user=user).values_list("name", flat=True))

        issue(other_profile, "elsewhere")
        issue(other_profile, "elsewhere_too")
        issue(classmate_profile, "classmate")
        issue(student, "first")
        second = issue(student, "second")
        self.assertEqual(names(), {"elsewhere", "elsewhere_too", "second"})
        self.assertTrue(SmarterAuthToken.objects.filter(user=classmate).exists())

        # an inactive key replaces nothing until it is activated, by a save as well as by activate().
        third = issue(student, "third", is_active=False)
        self.assertEqual(names(), {"elsewhere", "elsewhere_too", "second", "third"})
        second.save()
        self.assertIn("third", names())
        third.is_active = True
        third.save()
        self.assertEqual(names(), {"elsewhere", "elsewhere_too", "third"})

    def test_save_converts_name_to_snake_case(self):
        """Test that a name is stored in snake_case, so that ``get`` and ``describe`` report the same one."""
        self.auth_token.name = "Smarter-Admin Key"
        self.auth_token.save()
        self.auth_token.refresh_from_db()
        self.assertEqual(self.auth_token.name, "smarter_admin_key")

    def test_migration_converts_existing_names(self):
        """Test that migration 0004 converts the names that were saved before ``save()`` did so."""
        # pylint: disable=import-outside-toplevel
        from importlib import import_module

        from django.apps import apps

        migration = import_module("smarter.apps.core.drf.migrations.0004_smarterauthtoken_snake_case_names")
        SmarterAuthToken.objects.filter(pk=self.auth_token.pk).update(name="legacy-key-name")
        migration.forward(apps, None)
        self.auth_token.refresh_from_db()
        self.assertEqual(self.auth_token.name, "legacy_key_name")

    def test_save_sets_created(self):
        self.auth_token.user.is_staff = True
        self.assertIsInstance(self.auth_token.created, datetime)
        self.assertLess(self.auth_token.created, timezone.now())

    def test_has_permissions(self):

        logger.debug("testing permissions.")
        # object that is not a User should not have permissions
        user = object()
        self.assertFalse(
            SmarterAuthToken.objects.filter(pk=self.auth_token.pk).with_ownership_permission_for(user).exists()  # type: ignore
        )

        # superuser should have permissions to anything
        logger.debug("1.) testing permissions for superuser.")
        auth_token = (
            SmarterAuthToken.objects.filter(pk=self.auth_token.pk)
            .with_ownership_permission_for(self.admin_user)
            .exists()
        )
        self.assertTrue(auth_token)

        non_admin_same_account, _, non_admin_same_account_user_profile = mortal_user_factory(account=self.account)
        other_admin_same_account, _, other_admin_same_account_user_profile = admin_user_factory(account=self.account)
        try:
            logger.debug(
                "2.) testing permissions for non-staff user in same account.",
            )
            # non-staff user should not have permissions to anything
            auth_token = (
                SmarterAuthToken.objects.filter(pk=self.auth_token.pk)
                .with_ownership_permission_for(non_admin_same_account)
                .exists()
            )
            self.assertFalse(auth_token)

            logger.debug(
                "3.) testing permissions for staff user in same account.",
            )
            # staff user in same account should have permissions to anything in the account
            auth_token = (
                SmarterAuthToken.objects.filter(pk=self.auth_token.pk)
                .with_ownership_permission_for(other_admin_same_account)
                .exists()
            )
            self.assertTrue(auth_token)
        finally:
            factory_account_teardown(
                user=other_admin_same_account, account=None, user_profile=other_admin_same_account_user_profile
            )
            factory_account_teardown(
                user=non_admin_same_account, account=None, user_profile=non_admin_same_account_user_profile
            )

        # staff user in different account should not have permissions
        logger.debug(
            "4.) testing permissions for staff user in different account.",
        )
        staff_admin_different_account, different_account, staff_admin_different_account_user_profile = (
            admin_user_factory()
        )
        staff_admin_different_account.is_superuser = False
        staff_admin_different_account.is_staff = True
        staff_admin_different_account.save()
        try:
            auth_token = (
                SmarterAuthToken.objects.filter(pk=self.auth_token.pk)
                .with_ownership_permission_for(staff_admin_different_account)
                .exists()
            )
            self.assertFalse(auth_token)
        finally:
            factory_account_teardown(
                user=staff_admin_different_account,
                account=different_account,
                user_profile=staff_admin_different_account_user_profile,
            )

    def test_activate_deactivate_toggle(self):
        with patch.object(self.auth_token, "save") as mock_save:
            self.auth_token.is_active = False
            self.auth_token.activate()
            self.assertTrue(self.auth_token.is_active)
            mock_save.assert_called()
            self.auth_token.deactivate()
            self.assertFalse(self.auth_token.is_active)
            self.auth_token.toggle_active()
            self.assertTrue(self.auth_token.is_active)

    def test_accessed_sets_last_used_at(self):
        with patch.object(self.auth_token, "save") as mock_save:
            self.auth_token.last_used_at = None
            now = timezone.now()
            with patch("smarter.apps.core.drf.models.timezone.now", return_value=now):
                self.auth_token.accessed()
            self.assertEqual(self.auth_token.last_used_at, now)
            mock_save.assert_called_once()

    def test_accessed_updates_if_older_than_the_resolution(self):
        with patch.object(self.auth_token, "save") as mock_save:
            self.auth_token.last_used_at = timezone.now() - LAST_USED_RESOLUTION - timedelta(seconds=1)
            now = timezone.now()
            with patch("smarter.apps.core.drf.models.timezone.now", return_value=now):
                self.auth_token.accessed()
            self.assertEqual(self.auth_token.last_used_at, now)
            mock_save.assert_called_once()

    def test_accessed_does_not_update_if_recent(self):
        with patch.object(self.auth_token, "save") as mock_save:
            recent_time = timezone.now()
            self.auth_token.last_used_at = recent_time
            self.auth_token.accessed()
            self.assertEqual(self.auth_token.last_used_at, recent_time)
            mock_save.assert_not_called()

    def test_str_returns_identifier(self):
        self.assertIsInstance(str(self.auth_token), str)
        self.assertTrue(str(self.auth_token).startswith(self.auth_token.name))

    def test_unscoped_key_allows_everything(self):
        """A key without a resource scope may call any resource."""
        self.assertFalse(self.auth_token.is_scoped)
        self.assertTrue(self.auth_token.allows("proxy-abcd"))

    def test_scoped_key_allows_its_resource_only(self):
        """A key with a resource scope may call only that resource."""
        self.auth_token.resource_scope = "proxy-abcd"
        self.assertTrue(self.auth_token.is_scoped)
        self.assertTrue(self.auth_token.allows("proxy-abcd"))
        self.assertFalse(self.auth_token.allows("proxy-efgh"))

    def test_clone_keeps_the_resource_scope(self):
        """A clone of a key that is limited to one resource is limited to the same one."""
        self.auth_token.resource_scope = "proxy-abcd"
        self.auth_token.save()
        clone = self.auth_token.clone(new_name="scoped_clone")
        try:
            self.assertEqual(clone.resource_scope, "proxy-abcd")
        finally:
            clone.delete()

    def test_allowed_networks(self):
        """Networks are saved in canonical form, and only their addresses are allowed; without any, all are."""
        self.assertTrue(self.auth_token.allows_address("13.32.0.7"))
        self.assertTrue(self.auth_token.allows_address(None))
        self.auth_token.allowed_networks = ["8.8.4.7/24", "2001:4860::/32"]
        self.auth_token.save()
        self.auth_token.refresh_from_db()
        self.assertEqual(self.auth_token.allowed_networks, ["8.8.4.0/24", "2001:4860::/32"])
        self.assertTrue(self.auth_token.allows_address("8.8.4.4"))
        self.assertTrue(self.auth_token.allows_address("2001:4860:4860::8888"))
        self.assertFalse(self.auth_token.allows_address("13.32.0.7"))
        self.assertFalse(self.auth_token.allows_address(None))

    def test_invalid_allowed_networks_are_not_saved(self):
        """A network that isn't a CIDR range or an address is refused when the key is saved."""
        self.auth_token.allowed_networks = ["the office"]
        with self.assertRaises(ValueError):
            self.auth_token.save()

    def test_clone_keeps_the_allowed_networks(self):
        """A clone of a key that is limited to certain networks is limited to the same ones."""
        self.auth_token.allowed_networks = ["8.8.4.0/24"]
        self.auth_token.save()
        clone = self.auth_token.clone(new_name="networks_clone")
        try:
            self.assertEqual(clone.allowed_networks, ["8.8.4.0/24"])
        finally:
            clone.delete()

    def test_deleting_a_key_detaches_its_budgets(self):
        """Deleting a key detaches its budgets."""
        # pylint: disable=C0415
        from smarter.apps.core.account.models import Budget, ResourceConstraint

        api_key, _ = SmarterAuthToken.objects.create(  # type: ignore
            user=self.admin_user,
            user_profile=self.user_profile,
            name=f"key_with_budget_{self.hash_suffix}",
        )
        budget = Budget.objects.create(name=f"key_budget_{self.hash_suffix}")
        try:
            budget.attach(api_key)
            locator = api_key.record_locator
            self.assertTrue(ResourceConstraint.objects.filter(resource_locator=locator).exists())
            api_key.delete()
            self.assertFalse(ResourceConstraint.objects.filter(resource_locator=locator).exists())
        finally:
            budget.delete()
