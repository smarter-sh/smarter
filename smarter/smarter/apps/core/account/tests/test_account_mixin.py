"""Test AccountMixin, which gives a class a user, an account and a user profile that agree with each other."""

from typing import Union
from unittest.mock import MagicMock, patch

from django.core.exceptions import ObjectDoesNotExist
from django.test import RequestFactory

from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.common.exceptions import SmarterBusinessRuleViolationError
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

from .factories import (
    admin_user_factory,
    mortal_user_factory,
)

logger = logging.getSmarterLogger(__name__)


class TestAccountMixin(SmarterTestBase):
    """
    Test how AccountMixin finds the user, the account and the user profile that it wasn't given.

    A user without an account gets the account of their profile, an account number gets the account, and an account
    alone sets no user. A user who has no profile in the given account is refused. Two mixins are equal if their user
    profiles are, and have no order. The class creates an admin and an ordinary user of one account, and an ordinary
    user of another; it doesn't inherit from ``mixins.TestAccountMixin``, whose name it shares.
    """

    admin_user: User
    account: Account
    admin_user_profile: UserProfile
    mortal_user: User
    user_profile: UserProfile
    other_user: User
    other_account: Account
    other_user_profile: UserProfile

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        logger.debug("called.")
        cls.admin_user, cls.account, cls.admin_user_profile = admin_user_factory()
        cls.mortal_user, cls.account, cls.user_profile = mortal_user_factory(account=cls.account)
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()

    @classmethod
    def tearDownClass(cls) -> None:
        logger.debug("called.")
        instance = cls()
        # tear down the user, account, and user_profile
        cls._delete_if_exists(instance.user_profile, UserProfile.DoesNotExist)
        cls._delete_if_exists(instance.mortal_user, User.DoesNotExist)

        # tear down the admin user
        cls._delete_admin_user_profile()
        cls._delete_if_exists(cls.admin_user, User.DoesNotExist)

        cls._delete_if_exists(instance.account, Account.DoesNotExist)
        # tear down the other user, account, and user_profile
        cls._delete_if_exists(instance.other_user_profile, UserProfile.DoesNotExist)
        cls._delete_if_exists(instance.other_user, User.DoesNotExist)
        cls._delete_if_exists(instance.other_account, Account.DoesNotExist)
        super().tearDownClass()

    @staticmethod
    def _delete_if_exists(
        obj: Union[User, Account, UserProfile, None], does_not_exist: type[ObjectDoesNotExist]
    ) -> None:
        """
        Delete a fixture, if it was created and still exists.

        :param obj: The fixture, or None.
        :param does_not_exist: The model's ``DoesNotExist`` exception, which is ignored.
        """
        try:
            if obj:
                obj.delete()
        except does_not_exist:
            pass

    @classmethod
    def _delete_admin_user_profile(cls) -> None:
        """Delete the admin user's profile, if it exists."""
        try:
            up = UserProfile.get_cached_object(user=cls.admin_user)
            if up:
                up.delete()
        except UserProfile.DoesNotExist:
            pass

    def test_initializations(self) -> None:
        """A user and an account set the user's profile in the account."""
        # verify that the user, account, and user_profile are what we think they are
        instance = AccountMixin(user=self.mortal_user, account=self.account)
        self.assertEqual(instance.user, self.mortal_user)
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.user_profile, self.user_profile)

        # ditto for the other user, account, and user_profile
        other_instance = AccountMixin(user=self.other_user, account=self.other_account)
        self.assertEqual(other_instance.user, self.other_user)
        self.assertEqual(other_instance.account, self.other_account)
        self.assertEqual(other_instance.user_profile, self.other_user_profile)

        # verify that the user, account are different from the other_user, other_account
        self.assertNotEqual(self.mortal_user, self.other_user)
        self.assertNotEqual(self.account, self.other_account)
        self.assertNotEqual(self.user_profile, self.other_user_profile)
        self.assertNotEqual(instance.user, other_instance.user)
        self.assertNotEqual(instance.account, other_instance.account)
        self.assertNotEqual(instance.user_profile, other_instance.user_profile)

        # verify that the admin user is what we think it is and that it's profile is cached
        # and that it's associated with the same account as user.
        self.assertIsNotNone(self.admin_user)
        admin_user_profile = UserProfile.get_cached_object(user=self.admin_user, account=self.account)
        self.assertIsNotNone(admin_user_profile)
        if not isinstance(admin_user_profile, UserProfile):
            self.fail("Admin user profile should not be None")
        self.assertEqual(admin_user_profile.user, self.admin_user)
        self.assertEqual(admin_user_profile.account, self.account)

    def test_get_cached_admin_user_for_account(self) -> None:
        """The account's admin user is found."""
        admin_user = get_cached_admin_user_for_account(account=self.account)
        self.assertIsNotNone(admin_user)
        self.assertEqual(admin_user, self.admin_user)

    def test_get_cached_user_profile(self) -> None:
        """``UserProfile.get_cached_object()`` finds a profile by user, with and without the account."""
        user_profile = UserProfile.get_cached_object(user=self.mortal_user, account=self.account)
        self.assertIsNotNone(user_profile)
        self.assertEqual(user_profile, self.user_profile)

        # get the profile without providing an account
        user_profile = UserProfile.get_cached_object(user=self.mortal_user)
        self.assertIsNotNone(user_profile)
        self.assertEqual(user_profile, self.user_profile)

        # get the admin user profile
        user_profile = UserProfile.get_cached_object(user=self.admin_user)
        self.assertIsNotNone(user_profile)
        self.assertEqual(user_profile.cached_user, self.admin_user)  # type: ignore[return-value]

    def test_empty_initialization(self) -> None:
        """A mixin without arguments has no user, account or user profile."""
        instance = AccountMixin()
        self.assertIsNone(instance.user)
        self.assertIsNone(instance.account)
        self.assertIsNone(instance.user_profile)

    def test_user_initialization(self) -> None:
        """A user sets the account and the user profile."""
        instance = AccountMixin(user=self.mortal_user)
        self.assertEqual(instance.user, self.mortal_user)
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.user_profile, self.user_profile)

    def test_unset_user(self) -> None:
        """Setting the user to None is refused."""

        instance = AccountMixin(user=self.mortal_user)
        self.assertEqual(instance.user, self.mortal_user)
        # force lazy instantiations of account and user_profile.
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.user_profile, self.user_profile)

        # unset the user but leave the account unchanged.
        # should reinitialize with the admin user.
        with self.assertRaises(SmarterBusinessRuleViolationError):
            instance.user = None

    def test_unset_account(self) -> None:
        """After the account is set to None, it is found again from the user."""
        instance = AccountMixin(user=self.mortal_user)
        self.assertEqual(instance.user, self.mortal_user)
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.user_profile, self.user_profile)

        # should unset the account, but leave the user unchanged.
        # should reinitialize the account and user_profile based on the user.
        instance.account = None
        self.assertEqual(instance.user, self.mortal_user)
        self.assertEqual(instance.account, self.account)
        self.assertIsNotNone(instance.user_profile)
        self.assertEqual(instance.user_profile, self.user_profile)

    def test_unset_user_profile(self) -> None:
        """Setting the user profile to None is refused."""
        instance = AccountMixin(user=self.mortal_user)
        self.assertEqual(instance.user, self.mortal_user)
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.user_profile, self.user_profile)

        # unset the user_profile
        with self.assertRaises(SmarterBusinessRuleViolationError):
            instance.user_profile = None

    def test_set_account(self) -> None:
        """An account alone sets neither the user nor the user profile."""
        instance = AccountMixin(account=self.account)
        self.assertIsNotNone(self.account)
        self.assertIsNotNone(instance.account)
        self.assertEqual(instance.account, self.account)

        # verify that neither the user nor the user_profile are set.
        self.assertIsNone(instance.user)
        self.assertIsNone(instance.user_profile)

    def test_invalid_account_assignment(self) -> None:
        """A user and an account in which they have no profile are refused."""
        with self.assertRaises(UserProfile.DoesNotExist):
            AccountMixin(user=self.mortal_user, account=self.other_account)

    def test_account_number(self) -> None:
        """An account number sets the account, which can then be set to None."""
        instance = AccountMixin(account_number=self.account.account_number)
        self.assertIsNotNone(instance.account)
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.account_number, self.account.account_number)

        instance.account = None
        self.assertIsNone(instance.account)

    def unset_account_number(self) -> None:
        """Setting the account number to None removes the account."""
        instance = AccountMixin(account_number=self.account.account_number)
        self.assertIsNotNone(instance.account)
        self.assertEqual(instance.account, self.account)
        self.assertEqual(instance.account_number, self.account.account_number)

        instance.account_number = None
        self.assertIsNone(instance.account)
        self.assertIsNone(instance.account_number)

    def test_dunder_str(self):
        """``str()`` names the concrete class, without ANSI color codes."""

        class _Subclass(AccountMixin):
            """
            Subclass AccountMixin without adding anything to it.

            The test expects the string form to start with the name of this class.
            """

        instance = _Subclass(user=self.mortal_user, account=self.account)
        self.assertEqual(str(instance), f"_Subclass[{id(instance)}](user_profile={instance.user_profile})")
        self.assertNotIn("\x1b", str(instance))

    def test_dunder_repr(self):
        """``repr()`` is the same as ``str()``."""
        instance = AccountMixin(user=self.mortal_user, account=self.account)
        self.assertEqual(repr(instance), str(instance))

    def test_dunder_bool(self):
        """A mixin with a user and an account is true, and one without is false."""
        instance = AccountMixin(user=self.mortal_user, account=self.account)
        self.assertTrue(bool(instance))
        empty_instance = AccountMixin()
        self.assertFalse(bool(empty_instance))

    def test_dunder_hash(self):
        """The hash of a mixin is that of its user profile."""
        instance = AccountMixin(user=self.mortal_user, account=self.account)
        self.assertEqual(hash(instance), hash(instance.user_profile))

    def test_dunder_eq(self):
        """Mixins of the same user profile are equal."""
        instance1 = AccountMixin(user=self.mortal_user, account=self.account)
        instance2 = AccountMixin(user=self.mortal_user, account=self.account)
        instance3 = AccountMixin(user=self.other_user, account=self.other_account)
        self.assertEqual(instance1, instance2)
        self.assertNotEqual(instance1, instance3)
        self.assertNotEqual(instance1, object())

    def test_no_ordering(self):
        """Comparing two mixins by order is a TypeError."""
        instance1 = AccountMixin(user=self.mortal_user, account=self.account)
        instance2 = AccountMixin(user=self.other_user, account=self.other_account)
        for method in ("__lt__", "__le__", "__gt__", "__ge__"):
            with self.subTest(method=method):
                self.assertIs(getattr(instance1, method)(instance2), NotImplemented)
        # the test proves that AccountMixin has no order, so mypy rightly refuses the comparison.
        with self.assertRaises(TypeError):
            instance1 < instance2  # type: ignore[operator]  # pylint: disable=pointless-statement


class _BrokenUserProfile:
    """
    Stand in for a UserProfile whose user can't be read.

    Reading :attr:`user` raises the error that the test passed to the constructor. :class:`TestAccountMixinErrors` gives
    it to an AccountMixin as its user profile.
    """

    def __init__(self, error: Exception):
        self.error = error

    @property
    def user(self):
        raise self.error


class TestAccountMixinErrors(SmarterTestBase):
    """
    Test that AccountMixin's user, account and user profile are None if looking one up fails unexpectedly.

    Each lookup is made to raise an AttributeError, then a RuntimeError, by :class:`_BrokenUserProfile` or by a patch of
    the cached lookup. A request whose user isn't a User leaves the mixin without a user.
    """

    def test_request_with_an_unresolvable_user(self):
        """A request whose user isn't a User leaves the mixin without a user."""
        request = RequestFactory().get("/")
        request.user = MagicMock()
        instance = AccountMixin(request=request)
        self.assertIsNone(instance._user)

    def test_user_getter_errors(self):
        for error in (AttributeError("partial"), RuntimeError("broken")):
            with self.subTest(error=error):
                instance = AccountMixin()
                instance._user_profile = _BrokenUserProfile(error)  # type: ignore[assignment]
                self.assertIsNone(instance.user)

    def test_account_getter_errors(self):
        for error in (AttributeError("partial"), RuntimeError("broken")):
            with self.subTest(error=error):
                instance = AccountMixin()
                instance._user = MagicMock()
                with patch("smarter.apps.core.account.mixins.account.get_cached_account_for_user", side_effect=error):
                    self.assertIsNone(instance.account)

    def test_user_profile_getter_errors(self):
        for error in (AttributeError("partial"), RuntimeError("broken")):
            with self.subTest(error=error):
                instance = AccountMixin()
                instance._user = User(username="unsaved")
                with patch.object(UserProfile, "get_cached_object", side_effect=error):
                    self.assertIsNone(instance.user_profile)
