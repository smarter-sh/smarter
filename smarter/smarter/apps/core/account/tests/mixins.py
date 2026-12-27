"""
Provide the base classes that give a test an account and its users.

:class:`TestAccountMixin` is the base of most of Smarter's tests. :class:`DuplicateUsersMixin` adds users who share an
email address, for the tests of merging them.
"""

from datetime import datetime
from typing import Optional

from django.db import connection
from django.test import RequestFactory
from django.utils.crypto import get_random_string

from smarter.apps.core.account.migrations.utils.user_merge import (
    UNIQUE_EMAIL_INDEX,
    create_unique_email_index,
    drop_unique_email_index,
)
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

from .cleanup import purge_test_artifacts
from .factories import admin_user_factory, mortal_user_factory

DUPLICATE_USERNAME_PREFIX = "test_duplicate_user_"
"""The username prefix of the users that :class:`DuplicateUsersMixin` creates, so that they can be cleaned up."""

logger = logging.getSmarterLogger(__name__)


class TestAccountMixin(SmarterTestBase):
    """
    Provide an account with an admin user and an ordinary user to each test class that inherits from it.

    Tests throughout Smarter use it, since almost every resource belongs to a user of an account. :meth:`setUpClass`
    creates the fixtures once per class, and :meth:`tearDownClass` deletes them:

    - :attr:`account`: a new account;
    - :attr:`admin_user` and :attr:`user_profile`: a user of the account who is staff and a superuser, and their
      profile;
    - :attr:`non_admin_user` and :attr:`non_admin_user_profile`: a user of the account who is neither.

    The tests of a class share these rows, and nothing rolls back a test's changes, so a test that changes a fixture
    must restore it. :meth:`make_non_admin_an_account_admin` does so for the account admin role.

    A subclass that overrides :meth:`setUpClass`, :meth:`setUp` or their teardowns calls ``super()``:

    .. code-block:: python

        @classmethod
        def setUpClass(cls):
            super().setUpClass()
            cls.secret = Secret.objects.create(user_profile=cls.user_profile, name="example")
    """

    admin_user: User
    account: Account
    user_profile: UserProfile
    non_admin_user: User
    non_admin_user_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        """Create the account, the admin user and the ordinary user that every test of the class shares."""
        super().setUpClass()
        title = " start "
        msg = "*" * ((cls.line_width - len(title)) // 2) + title + "*" * ((cls.line_width - len(title)) // 2)
        logger.debug(msg)
        cls.admin_user, cls.account, cls.user_profile = admin_user_factory()
        cls.non_admin_user, _, cls.non_admin_user_profile = mortal_user_factory(account=cls.account)

    @classmethod
    def tearDownClass(cls):
        title = " end "
        msg = "*" * ((cls.line_width - len(title)) // 2) + title + "*" * ((cls.line_width - len(title)) // 2)
        logger.debug(msg)
        try:
            cls.delete_account_fixtures()
        finally:
            super().tearDownClass()

    @classmethod
    def delete_account_fixtures(cls) -> None:
        """
        Delete the class's account, its profiles and both users, then whatever else tests left behind.

        Each step runs even if the one before it failed, and a failure is logged rather than hidden. A cleanup that
        stops halfway would leave an account without members, or users without profiles, that nothing finds again. See
        :mod:`smarter.apps.core.account.tests.cleanup`.
        """
        account_id = cls.account.pk
        user_ids = [cls.admin_user.pk, cls.non_admin_user.pk]
        steps = (
            ("contacts", lambda: AccountContact.objects.filter(account_id=account_id).delete()),
            ("profiles", lambda: UserProfile.objects.filter(account_id=account_id).delete()),
            ("users", lambda: User.objects.filter(pk__in=user_ids).delete()),
            ("account", lambda: Account.objects.filter(pk=account_id).delete()),
            ("leftovers", purge_test_artifacts),
        )
        for label, step in steps:
            try:
                step()
            # pylint: disable=W0718
            except Exception as e:
                logger.error(
                    "could not delete the %s of account id %s: %s",
                    label,
                    account_id,
                    type(e).__name__,
                )

    def setUp(self):
        """Copy the class's fixtures to the instance, and clear the manifest and model of the test before."""
        super().setUp()
        # Assign class-level user/account attributes to instance for reliable access
        self.admin_user = self.__class__.admin_user
        self.account = self.__class__.account
        self.user_profile = self.__class__.user_profile
        self.non_admin_user = self.__class__.non_admin_user
        self.non_admin_user_profile = self.__class__.non_admin_user_profile
        self._manifest = None
        self._manifest_path = None
        self._manifest_data = None
        self._model = None
        title = f" {self._testMethodName}() "
        msg = "-" * ((self.line_width - len(title)) // 2) + title + "-" * ((self.line_width - len(title)) // 2)
        logger.debug(msg)

    def tearDown(self):
        """Clear the test's manifest and model."""
        title = f" {self._testMethodName}() "
        msg = "-" * ((self.line_width - len(title)) // 2) + title + "-" * ((self.line_width - len(title)) // 2)
        logger.debug(msg)
        self._manifest = None
        self._manifest_path = None
        self._manifest_data = None
        self._model = None
        super().tearDown()

    @property
    def ready(self) -> bool:
        """
        True if the test case is ready.

        If a fixture is missing, the assertion of it fails the test.
        """
        if not super().ready:
            return False

        self.assertIsNotNone(self.account, "Account not initialized in ready() check.")
        self.assertIsNotNone(self.admin_user, "Admin user not initialized in ready() check.")
        self.assertIsNotNone(self.user_profile, "Admin user profile not initialized in ready() check.")
        self.assertIsNotNone(self.non_admin_user, "Non-admin user not initialized in ready() check.")
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in ready() check.")

        return True

    def make_non_admin_an_account_admin(self) -> UserProfile:
        """
        Make ``non_admin_user`` the account admin of the test account, for this test only.

        It sets ``UserProfile.is_account_admin`` with ``save()``, not ``update()``: the permission queries read the
        user's cached profiles, which ``save()`` refreshes. The user stays neither staff nor superuser, and is an
        ordinary member again after the test.

        :returns: The profile, an account admin.
        """
        member = UserProfile.objects.get(pk=self.non_admin_user_profile.pk)
        member.is_account_admin = True
        member.save()
        self.addCleanup(self.unset_account_admin, member)
        return member

    def unset_account_admin(self, user_profile: UserProfile) -> None:
        """
        Make the profile an ordinary member of its account again.

        :param user_profile: The profile.
        """
        user_profile.is_account_admin = False
        user_profile.save()

    def request_factory(self) -> RequestFactory:
        """Return a Django RequestFactory."""

        factory = RequestFactory()
        return factory


class DuplicateUsersMixin(TestAccountMixin):
    """
    Provide users who share an email address, which the unique index on ``auth_user.email`` forbids.

    The tests of merging duplicate users inherit from it: ``test_user_merge`` and ``test_merge_duplicate_users``. The
    index is dropped for the test class, and created again afterwards. Every user that :meth:`duplicate_user` created,
    and that a merge didn't delete, is deleted after each test.
    """

    @staticmethod
    def unique_email_index_exists() -> bool:
        """Return True if ``auth_user`` has the unique index on email addresses."""
        with connection.cursor() as cursor:
            cursor.execute("SHOW INDEX FROM auth_user WHERE Key_name = %s", [UNIQUE_EMAIL_INDEX])
            rows = cursor.fetchall()
        return len(rows) > 0

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.unique_email_index_exists():
            with connection.schema_editor(atomic=False) as editor:
                drop_unique_email_index(editor)

    def tearDown(self):
        User.objects.filter(username__startswith=DUPLICATE_USERNAME_PREFIX).delete()
        super().tearDown()

    @classmethod
    def tearDownClass(cls):
        try:
            User.objects.filter(username__startswith=DUPLICATE_USERNAME_PREFIX).delete()
            if not cls.unique_email_index_exists():
                with connection.schema_editor(atomic=False) as editor:
                    create_unique_email_index(editor)
        finally:
            super().tearDownClass()

    def duplicate_user(
        self,
        email: str,
        last_login: Optional[datetime] = None,
        password: Optional[str] = None,
        account: Optional[Account] = None,
        with_profile: bool = True,
    ) -> User:
        """
        Create a user, and a profile in ``account``.

        :param email: The email address, which another user may already have.
        :param last_login: When the user last signed in, or ``None`` if they never did.
        :param password: The password, or ``None`` for an unusable one, as social sign-in leaves.
        :param account: The profile's account. Default: the test class's account.
        :param with_profile: Create the profile.
        :returns: The user.
        """
        username = f"{DUPLICATE_USERNAME_PREFIX}{get_random_string(10).lower()}"
        user = User.objects.create_user(username=username, email=email, password=password)
        if last_login is not None:
            user.last_login = last_login
            user.save(update_fields=["last_login"])
        if with_profile:
            profile_account = account or self.account
            UserProfile.objects.create(user=user, account=profile_account, is_test=True)
        return user
