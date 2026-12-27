# pylint: disable=wrong-import-position
"""Test which resources each kind of user may read and manage, with MetaDataWithOwnershipModelManager."""

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.models.metadata_with_ownership import (
    SmarterQuerySetWithPermissions,
)
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class TestMetaDataWithOwnershipModelManager(TestAccountMixin):
    """
    Test the manager's permission querysets, for four users of three accounts.

    The users are:

    1. the Smarter admin: a superuser and staff, who belongs to the Smarter account;
    2. the admin user: staff of account 1, who isn't a superuser in this class;
    3. the non-admin user: an ordinary user of account 1;
    4. the other non-admin user: an ordinary user of account 2.

    The class creates a Secret for each of them, and each test compares the rows that a user gets with the expected
    ones. The read permission is tested on the generic queryset, with Secret's rows. Secret's own queryset is narrower,
    because a Secret holds a credential: see
    ``smarter.apps.core.secret.tests.test_secret_orm.TestSecretQuerySetPermissions``.
    """

    other_non_admin_user: User
    other_account: Account
    other_non_admin_user_profile: UserProfile
    secret_non_admin_user: Secret
    secret_other_non_admin_user: Secret
    secret_admin_user: Secret
    secret_smarter_admin_user: Secret
    secrets: list[Secret]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # we want our test admin user to only have staff status, but not superuser status,
        # so that we can test the RBAC methods for a user with elevated permissions but not full superuser access
        cls.admin_user.is_superuser = False
        cls.admin_user.save()

        cls.other_non_admin_user, cls.other_account, cls.other_non_admin_user_profile = mortal_user_factory()

        cls.secret_non_admin_user = Secret.objects.create(
            sharing="shared",
            name="Test Secret Non-Admin User Account 1",
            encrypted_value=Secret.encrypt("supersecret1"),
            user_profile=cls.non_admin_user_profile,
        )
        cls.secret_other_non_admin_user = Secret.objects.create(
            sharing="shared",
            name="Test Secret Other Non-Admin User Account 2",
            encrypted_value=Secret.encrypt("supersecret3"),
            user_profile=cls.other_non_admin_user_profile,
        )
        cls.secret_admin_user = Secret.objects.create(
            sharing="shared",
            name="Test Secret Admin User Account 1",
            encrypted_value=Secret.encrypt("supersecret2"),
            user_profile=cls.user_profile,
        )
        cls.secret_smarter_admin_user = Secret.objects.create(
            name="Test Secret Smarter Admin User Smarter Account",
            encrypted_value=Secret.encrypt("supersecret4"),
            user_profile=smarter_cached_objects.smarter_admin_user_profile,
        )
        cls.secrets = [
            cls.secret_non_admin_user,
            cls.secret_other_non_admin_user,
            cls.secret_admin_user,
            cls.secret_smarter_admin_user,
        ]
        logger.debug("Created secrets for testing: %s", [secret.name for secret in cls.secrets])

    @classmethod
    def tearDownClass(cls):
        try:
            for secret in cls.secrets:
                secret.delete()
        # pylint: disable=W0718
        except Exception:
            logger.exception("Failed to delete secrets during tearDownClass.")
        finally:
            factory_account_teardown(
                user=cls.other_non_admin_user, account=cls.other_account, user_profile=cls.other_non_admin_user_profile
            )
            super().tearDownClass()

    def generic(self) -> SmarterQuerySetWithPermissions[Secret]:
        """Return the generic permission queryset of every model with ownership, over Secret's rows."""
        return SmarterQuerySetWithPermissions(Secret)

    def test_with_read_permission_for_smarter_admin_user(self):
        """``with_read_permission_for()`` returns the secrets that the Smarter admin may read."""

        secrets = self.generic().with_read_permission_for(smarter_cached_objects.smarter_admin_user_profile.user)  # type: ignore
        # yes
        self.assertIn(
            self.secret_smarter_admin_user, secrets, "Smarter admin user should have access to their own secret."
        )
        self.assertIn(self.secret_admin_user, secrets, "Smarter admin user should have access to admin user's secret.")
        self.assertIn(
            self.secret_non_admin_user, secrets, "Smarter admin user should have access to non-admin user's secret."
        )
        self.assertIn(
            self.secret_other_non_admin_user,
            secrets,
            "Smarter admin user should have access to other non-admin user's secret.",
        )

    def test_with_ownership_permission_for_smarter_admin_user(self):
        """``with_ownership_permission_for()`` returns the secrets that the Smarter admin may manage."""

        secrets = Secret.objects.with_ownership_permission_for(smarter_cached_objects.smarter_admin_user_profile.user)  # type: ignore
        # yes
        self.assertIn(
            self.secret_smarter_admin_user,
            secrets,
            "Smarter admin user should have ownership access to their own secret.",
        )
        self.assertIn(
            self.secret_admin_user, secrets, "Smarter admin user should have ownership access to admin user's secret."
        )
        self.assertIn(
            self.secret_non_admin_user,
            secrets,
            "Smarter admin user should have ownership access to non-admin user's secret.",
        )
        self.assertIn(
            self.secret_other_non_admin_user,
            secrets,
            "Smarter admin user should have ownership access to other non-admin user's secret.",
        )

    def test_with_read_permission_for_admin_user(self):
        """``with_read_permission_for()`` returns the secrets that the admin user may read."""

        secrets = self.generic().with_read_permission_for(self.admin_user)
        # yes
        self.assertIn(self.secret_admin_user, secrets, "Admin user should have access to their own secret.")
        self.assertIn(self.secret_non_admin_user, secrets, "Admin user should have access to non-admin user's secret.")
        self.assertIn(
            self.secret_smarter_admin_user, secrets, "Admin user should have access to smarter admin user's secret."
        )

        # no. wrong account
        self.assertNotIn(
            self.secret_other_non_admin_user, secrets, "Admin user should have access to other non-admin user's secret."
        )

    def test_with_ownership_permission_for_admin_user(self):
        """``with_ownership_permission_for()`` returns the secrets that the admin user may manage."""

        secrets = Secret.objects.with_ownership_permission_for(self.admin_user)
        # yes
        self.assertIn(self.secret_admin_user, secrets, "Admin user should have ownership access to their own secret.")
        self.assertIn(
            self.secret_non_admin_user, secrets, "Admin user should have ownership access to non-admin user's secret."
        )

        # no. wrong account
        self.assertNotIn(
            self.secret_smarter_admin_user,
            secrets,
            "Admin user should not have ownership access to smarter admin user's secret.",
        )
        self.assertNotIn(
            self.secret_other_non_admin_user,
            secrets,
            "Admin user should not have ownership access to other non-admin user's secret.",
        )

    def test_with_read_permission_for_non_admin_user(self):
        """``with_read_permission_for()`` returns the secrets that the non-admin user may read."""

        secrets = self.generic().with_read_permission_for(self.non_admin_user)
        # yes
        self.assertIn(self.secret_non_admin_user, secrets, "Non-admin user should have access to their own secret.")
        self.assertIn(self.secret_admin_user, secrets, "Non-admin user should have access to admin user's secret.")
        self.assertIn(
            self.secret_smarter_admin_user, secrets, "Non-admin user should have access to smarter admin user's secret."
        )

        # no. wrong account
        self.assertNotIn(
            self.secret_other_non_admin_user,
            secrets,
            "Non-admin user should not have access to other non-admin user's secret.",
        )

    def test_with_ownership_permission_for_non_admin_user(self):
        """``with_ownership_permission_for()`` returns the secrets that the non-admin user may manage."""

        secrets = Secret.objects.with_ownership_permission_for(self.non_admin_user)
        # yes
        self.assertIn(
            self.secret_non_admin_user, secrets, "Non-admin user should have ownership access to their own secret."
        )

        # no. not the owner
        self.assertNotIn(
            self.secret_admin_user, secrets, "Non-admin user should not have ownership access to admin user's secret."
        )
        self.assertNotIn(
            self.secret_smarter_admin_user,
            secrets,
            "Non-admin user should not have ownership access to smarter admin user's secret.",
        )
        self.assertNotIn(
            self.secret_other_non_admin_user,
            secrets,
            "Non-admin user should not have ownership access to other non-admin user's secret.",
        )

    def test_with_read_permission_for_other_non_admin_user(self):
        """``with_read_permission_for()`` returns the secrets that the other non-admin user may read."""

        secrets = self.generic().with_read_permission_for(self.other_non_admin_user)
        # yes
        self.assertIn(
            self.secret_other_non_admin_user, secrets, "Other non-admin user should have access to their own secret."
        )
        self.assertIn(
            self.secret_smarter_admin_user,
            secrets,
            "Other non-admin user should have access to smarter admin user's secret.",
        )

        # no. wrong account
        self.assertNotIn(
            self.secret_admin_user, secrets, "Other non-admin user should not have access to admin user's secret."
        )
        self.assertNotIn(
            self.secret_non_admin_user,
            secrets,
            "Other non-admin user should not have access to non-admin user's secret.",
        )

    def test_with_ownership_permission_for_other_non_admin_user(self):
        """``with_ownership_permission_for()`` returns the secrets that the other non-admin user may manage."""

        secrets = Secret.objects.with_ownership_permission_for(self.other_non_admin_user)
        # yes
        self.assertIn(
            self.secret_other_non_admin_user,
            secrets,
            "Other non-admin user should have ownership access to their own secret.",
        )

        # no. not the owner
        self.assertNotIn(
            self.secret_admin_user,
            secrets,
            "Other non-admin user should not have ownership access to admin user's secret.",
        )
        self.assertNotIn(
            self.secret_non_admin_user,
            secrets,
            "Other non-admin user should not have ownership access to non-admin user's secret.",
        )
        self.assertNotIn(
            self.secret_smarter_admin_user,
            secrets,
            "Other non-admin user should not have ownership access to smarter admin user's secret.",
        )
