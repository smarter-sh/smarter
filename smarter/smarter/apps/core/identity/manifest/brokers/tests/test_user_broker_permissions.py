"""Test who may change a user with a manifest, and SAMUserBroker's memberships, passwords and dependencies."""

import os
from unittest.mock import MagicMock, PropertyMock, patch

from django.db.models import QuerySet

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.identity.manifest.brokers.user import (
    SAMUserBroker,
    SAMUserBrokerError,
)
from smarter.apps.core.identity.manifest.models.user.spec import (
    SAMUserAccountMembership,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotReadyError,
    SAMBrokerPermissionError,
)

ADMIN_COMMANDS = ("apply", "delete", "deploy", "undeploy")


class TestSmarterUserBrokerPermissions(TestSAMBrokerBaseClass):
    """
    Test who may change a user, their account memberships and their password through a User manifest.

    A username is unique on the whole platform, and a person may belong to several accounts. Whoever could change a
    user's email address, password or staff status would therefore control that person's identity in every account. For
    this reason, only a superuser may apply, delete, deploy or undeploy a User, and an account's administrator may not.
    The broker also checks each change itself, as a second line of defense, and those checks are called directly here. A
    manifest never removes a membership, because that would delete the resources that the user owns in the account.

    The class also covers ``deploy()`` and ``undeploy()``, the resources that depend on a user, and a missing or wrong
    manifest.

    The users, accounts and Secrets are real rows. :meth:`patch_property` replaces the broker's user and brokered user,
    so that each test acts as a different person on a different user. Manifests are frozen, so :meth:`with_accounts` and
    :meth:`with_password_secret` replace the broker's manifest with a changed copy.
    """

    def setUp(self):
        super().setUp()
        self._broker_class = SAMUserBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("user.yaml")

    @property
    def SAMBrokerClass(self) -> type[SAMUserBroker]:
        return SAMUserBroker

    @property
    def broker(self) -> SAMUserBroker:
        return super().broker  # type: ignore[return-value]

    def patch_property(self, name: str, value) -> PropertyMock:
        """
        Replace a property of SAMUserBroker until the end of the test.

        :param name: The property's name.
        :param value: The value that the property returns.
        :returns: The mock that replaces the property.
        """
        patcher = patch.object(SAMUserBroker, name, new_callable=PropertyMock, return_value=value)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def throwaway_user(self, is_active: bool) -> User:
        """
        Create a user who belongs to no account, and who is deleted after the test.

        :param is_active: Whether the user may sign in.
        :returns: The user, whose username contains the test's name.
        """
        user = User.objects.create(username=f"test_user_broker_perm_{self._testMethodName}"[:150], is_active=is_active)
        self.addCleanup(user.delete)
        return user

    def test_admin_commands_require_a_user(self):
        """``apply()``, ``delete()``, ``deploy()`` and ``undeploy()`` refuse a request without a User."""
        broker = self.broker
        self.patch_property("user", None)
        for command in ADMIN_COMMANDS:
            with self.subTest(command=command), self.assertRaises(SAMUserBrokerError):
                getattr(broker, command)(self.request)

    def test_admin_commands_require_a_superuser(self):
        """``apply()``, ``delete()``, ``deploy()`` and ``undeploy()`` refuse a user who isn't a superuser."""
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        self.patch_property("user_profile", self.non_admin_user_profile)
        for command in ADMIN_COMMANDS:
            with self.subTest(command=command), self.assertRaises(SAMBrokerPermissionError):
                getattr(broker, command)(self.request)

    def test_an_account_admin_is_refused(self):
        """An account's administrator who isn't a superuser may not apply, delete, deploy or undeploy a User."""
        member = UserProfile.objects.get(pk=self.non_admin_user_profile.pk)
        member.is_account_admin = True
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        self.patch_property("user_profile", member)
        self.assertTrue(broker.administers_account)
        for command in ADMIN_COMMANDS:
            with self.subTest(command=command), self.assertRaises(SAMBrokerPermissionError):
                getattr(broker, command)(self.request)

    def test_another_accounts_user_is_refused(self):
        """Someone who isn't a superuser can't change a user who doesn't belong to their account."""
        outsider = self.throwaway_user(is_active=True)
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        self.patch_property("account", self.account)
        self.patch_property("brokered_user", outsider)
        with self.assertRaisesRegex(SAMUserBrokerError, "belongs to another account"):
            broker.check_authority_over_user(SmarterJournalCliCommands.APPLY)

    def test_only_staff_change_is_staff(self):
        """A user who isn't staff can't make anyone staff, themselves included."""
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        self.patch_property("account", self.account)
        self.patch_property("brokered_user", self.non_admin_user)
        manifest = broker.manifest
        assert manifest is not None
        config = manifest.spec.config.model_copy(update={"isStaff": True})
        spec = manifest.spec.model_copy(update={"config": config})
        self.patch_property("manifest", manifest.model_copy(update={"spec": spec}))
        with self.assertRaisesRegex(SAMUserBrokerError, "Only staff may change whether a user is staff"):
            broker.check_authority_over_user(SmarterJournalCliCommands.APPLY)

    def test_superuser_may_change_anyone(self):
        """A superuser may change a user who doesn't belong to their account."""
        outsider = self.throwaway_user(is_active=True)
        broker = self.broker
        self.patch_property("user", self.admin_user)
        self.patch_property("brokered_user", outsider)
        broker.check_authority_over_user(SmarterJournalCliCommands.APPLY)

    def with_accounts(self, *memberships: tuple[str, bool]):
        """
        Replace the broker's manifest with a copy whose ``spec.accounts`` lists the given memberships.

        The copy also has an email address of its own, because the address in ``data/user.yaml`` belongs to another
        user.

        :param memberships: The account number of each membership, and whether the user administers the account.
        :returns: The memberships, as entries of ``spec.accounts``.
        """
        manifest = self.broker.manifest
        assert manifest is not None
        accounts = []
        for account_number, is_account_admin in memberships:
            accounts.append(SAMUserAccountMembership(accountNumber=account_number, isAccountAdmin=is_account_admin))
        # an email of the test's own: emails are unique, and the manifest's belongs to another user.
        config = manifest.spec.config.model_copy(update={"email": f"{self._testMethodName}@example.com"})
        spec = manifest.spec.model_copy(update={"accounts": accounts, "config": config})
        self.patch_property("manifest", manifest.model_copy(update={"spec": spec}))
        return accounts

    def departments(self) -> tuple[Account, Account]:
        """
        Create two accounts, such as the departments of an organization, each with one ordinary user.

        The purge at the end of the test run deletes the accounts and their users.

        :returns: The two accounts.
        """
        _, hr, _ = mortal_user_factory()
        _, accounting, _ = mortal_user_factory()
        return hr, accounting

    def test_superuser_applies_memberships(self):
        """``apply()`` makes the user a member of each listed account, and of no other, with the listed role."""
        hr, accounting = self.departments()
        member = self.throwaway_user(is_active=True)
        self.with_accounts((str(hr.account_number), True), (str(accounting.account_number), False))
        broker = self.broker
        self.patch_property("user", self.admin_user)
        self.patch_property("brokered_user", member)

        response = broker.apply(self.request)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(UserProfile.objects.get(user=member, account=hr).is_account_admin)
        self.assertFalse(UserProfile.objects.get(user=member, account=accounting).is_account_admin)
        # the user doesn't join the account of the superuser who applied it.
        self.assertFalse(UserProfile.objects.filter(user=member, account=self.account).exists())

    def test_memberships_are_never_removed(self):
        """A user remains a member of an account that a later manifest omits."""
        hr, accounting = self.departments()
        member = self.throwaway_user(is_active=True)
        broker = self.broker
        both = self.with_accounts((str(hr.account_number), False), (str(accounting.account_number), False))
        broker.apply_memberships(member, both)
        only_hr = self.with_accounts((str(hr.account_number), True))
        broker.apply_memberships(member, only_hr)
        self.assertTrue(UserProfile.objects.get(user=member, account=hr).is_account_admin)
        self.assertTrue(UserProfile.objects.filter(user=member, account=accounting).exists())

    def test_unknown_account_is_not_found(self):
        """A membership of an account that doesn't exist is refused."""
        member = self.throwaway_user(is_active=True)
        unknown = self.with_accounts(("0000-0000-0042", False))
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.apply_memberships(member, unknown)

    def test_only_administrators_add_members(self):
        """Someone who isn't a superuser may add members only to an account that they administer."""
        hr, _ = self.departments()
        self.with_accounts((str(hr.account_number), False))
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        with self.assertRaisesRegex(SAMUserBrokerError, f"Only an administrator of account {hr.account_number}"):
            broker.check_authority_over_memberships(SmarterJournalCliCommands.APPLY)

        # an administrator of HR, who isn't staff, may add members to HR.
        profile = UserProfile.objects.create(
            user=self.non_admin_user, account=hr, name="hr_admin", is_account_admin=True
        )
        self.addCleanup(UserProfile.objects.filter(pk=profile.pk).delete)
        broker.check_authority_over_memberships(SmarterJournalCliCommands.APPLY)

    def test_staff_of_another_account_add_no_members(self):
        """Staff can't add members, themselves included, to an account that they don't belong to."""
        hr, _ = self.departments()
        self.with_accounts((str(hr.account_number), True))
        staff = User.objects.create(username=f"test_user_broker_staff_{self.hash_suffix}", is_staff=True)
        self.addCleanup(staff.delete)
        broker = self.broker
        self.patch_property("user", staff)
        with self.assertRaisesRegex(SAMUserBrokerError, f"Only an administrator of account {hr.account_number}"):
            broker.check_authority_over_memberships(SmarterJournalCliCommands.APPLY)

    def test_describe_shows_memberships_to_a_superuser(self):
        """The manifest lists the user's memberships for a superuser, and omits them for anyone else."""
        hr, _ = self.departments()
        member = self.throwaway_user(is_active=True)
        profile = UserProfile.objects.create(user=member, account=hr, name="member", is_account_admin=True)
        self.addCleanup(UserProfile.objects.filter(pk=profile.pk).delete)
        broker = self.broker
        self.patch_property("brokered_user", member)
        self.patch_property("user", self.admin_user)
        memberships = broker.memberships_for_manifest()
        assert memberships is not None
        self.assertEqual([(m.accountNumber, m.isAccountAdmin) for m in memberships], [(str(hr.account_number), True)])
        self.patch_property("user", self.non_admin_user)
        self.assertIsNone(broker.memberships_for_manifest())

    def with_password_secret(self, secret_name: str):
        """
        Replace the broker's manifest with a copy whose ``passwordSecret`` is the given name.

        :param secret_name: The name of a Secret, which need not exist.
        """
        manifest = self.broker.manifest
        assert manifest is not None
        config = manifest.spec.config.model_copy(
            update={"passwordSecret": secret_name, "email": f"{self._testMethodName}@example.com"}
        )
        spec = manifest.spec.model_copy(update={"config": config})
        self.patch_property("manifest", manifest.model_copy(update={"spec": spec}))

    def password_secret(self, value: str) -> Secret:
        """
        Create a Secret that belongs to the admin user, and that is deleted after the test.

        :param value: The value to encrypt, which is the password.
        :returns: The Secret.
        """
        name = f"test_password_{self._testMethodName}"[:100]
        secret = Secret.objects.create(user_profile=self.user_profile, name=name, encrypted_value=Secret.encrypt(value))
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def test_superuser_sets_password_from_secret(self):
        """``apply()`` sets the user's password to the value of the Secret that ``passwordSecret`` names."""
        secret = self.password_secret("a-published-demo-password")
        member = self.throwaway_user(is_active=True)
        self.with_password_secret(secret.name)
        broker = self.broker
        self.patch_property("user", self.admin_user)
        self.patch_property("brokered_user", member)

        response = broker.apply(self.request)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(User.objects.get(pk=member.pk).check_password("a-published-demo-password"))

    def test_only_a_superuser_sets_passwords(self):
        """A manifest with a ``passwordSecret`` is refused unless a superuser applies it."""
        self.with_password_secret("any_secret")
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        with self.assertRaisesRegex(SAMUserBrokerError, "Only a superuser may set a user's password"):
            broker.check_authority_over_user(SmarterJournalCliCommands.APPLY)

    def test_missing_password_secret_is_not_found(self):
        """A ``passwordSecret`` that names no Secret raises SAMBrokerNotFoundError."""
        member = self.throwaway_user(is_active=True)
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.set_password_from_secret(member, f"no_such_secret_{self.hash_suffix}")

    def test_password_secret_of_another_account_is_not_found(self):
        """Not even a superuser can set a password from a Secret of another account, the Smarter account included."""
        name = f"test_password_elsewhere_{self.hash_suffix}"
        other_user, other_account, other_profile = mortal_user_factory()
        self.addCleanup(Account.objects.filter(pk=other_account.pk).delete)
        self.addCleanup(User.objects.filter(pk=other_user.pk).delete)
        self.addCleanup(UserProfile.objects.filter(pk=other_profile.pk).delete)
        for owner in (other_profile, get_cached_smarter_admin_user_profile()):
            secret = Secret.objects.create(user_profile=owner, name=name, encrypted_value=Secret.encrypt("v"))
            self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        member = self.throwaway_user(is_active=True)
        self.patch_property("user", self.admin_user)
        with self.assertRaisesRegex(SAMBrokerNotFoundError, "not yours to use"):
            self.broker.set_password_from_secret(member, name)

    def test_commands_without_a_brokered_user(self):
        """Without a brokered user, deploy and undeploy aren't ready, and delete and describe find nothing."""
        broker = self.broker
        self.patch_property("user", self.admin_user)
        self.patch_property("brokered_user", None)
        for command in ("deploy", "undeploy"):
            with self.subTest(command=command), self.assertRaises(SAMBrokerNotReadyError):
                getattr(broker, command)(self.request)
        for command in ("delete", "describe"):
            with self.subTest(command=command), self.assertRaises(SAMBrokerNotFoundError):
                getattr(broker, command)(self.request)
        self.assertEqual(broker.dependencies(), [])

    def test_deploy_and_undeploy(self):
        """``deploy()`` activates the brokered user, and ``undeploy()`` deactivates them."""
        user = self.throwaway_user(is_active=False)
        broker = self.broker
        self.patch_property("user", self.admin_user)
        self.patch_property("brokered_user", user)
        self.assertEqual(broker.deploy(self.request).status_code, 200)
        self.assertTrue(User.objects.get(pk=user.pk).is_active)
        self.assertEqual(broker.undeploy(self.request).status_code, 200)
        self.assertFalse(User.objects.get(pk=user.pk).is_active)

    def test_deploy_failure(self):
        """``deploy()`` and ``undeploy()`` raise SAMUserBrokerError if the user can't be saved."""
        broker = self.broker
        self.patch_property("user", self.admin_user)
        failing_user = MagicMock(is_active=False, email="x@example.com")
        failing_user.save.side_effect = RuntimeError("boom")
        self.patch_property("brokered_user", failing_user)
        with self.assertRaises(SAMUserBrokerError):
            broker.deploy(self.request)
        failing_user.is_active = True
        with self.assertRaisesRegex(SAMUserBrokerError, "Failed to undeploy"):
            broker.undeploy(self.request)

    def test_dependencies_of_a_user(self):
        """A user with no resources has no dependencies."""
        user = self.throwaway_user(is_active=True)
        broker = self.broker
        self.patch_property("brokered_user", user)
        self.assertEqual(broker.dependencies(), [])

    def test_dependents_are_the_owned_models(self):
        """``dependents()`` returns the user's own rows of each model in ``Brokers.owned_models()``."""
        catalog = Catalog.objects.create(
            name=f"test_user_dependents_{self.hash_suffix}", user_profile=self.non_admin_user_profile
        )
        self.addCleanup(Catalog.objects.filter(pk=catalog.pk).delete)
        dependents = SAMUserBroker.dependents(self.non_admin_user)
        owned = Brokers.owned_models()
        self.assertEqual([kind for kind, _ in dependents], [kind for kind, _ in owned])
        for (kind, queryset), (_, model) in zip(dependents, owned):
            with self.subTest(kind=kind):
                # SAMDependents declares each kind's rows as an Iterable; a User's are always a QuerySet.
                assert isinstance(queryset, QuerySet)
                self.assertIs(queryset.model, model)
        catalogs = dict(dependents)["Catalog"]
        self.assertEqual(list(catalogs), [catalog])
        self.assertTrue(SAMUserBroker.has_dependents(self.non_admin_user))

    def test_manifest_required(self):
        """``apply()``, ``describe()`` and both conversions need a manifest."""
        broker = self.broker
        self.patch_property("user", self.admin_user)
        self.patch_property("manifest", None)
        with self.assertRaises(SAMUserBrokerError):
            broker.apply(self.request)
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.describe(self.request)
        with self.assertRaises(SAMUserBrokerError):
            broker.manifest_to_django_orm()
        with self.assertRaises(SAMUserBrokerError):
            broker.django_orm_to_manifest_dict()

    def test_manifest_of_the_wrong_type(self):
        """A manifest that isn't a SAMUser is rejected."""
        broker = self.broker
        broker._manifest = {"kind": "User"}  # type: ignore[assignment]
        with self.assertRaises(SAMUserBrokerError):
            _ = broker.manifest
