"""Test the cases of AccountMixin that test_mixins.py doesn't: lazy lookups, immutability, ordering and API keys."""

from unittest.mock import PropertyMock, patch

from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.exceptions import SmarterBusinessRuleViolationError

from .mixins import TestAccountMixin


class TestAccountMixinMore(TestAccountMixin):
    """
    Test that AccountMixin looks up a missing value when it is first read, and never changes one that is set.

    The tests set the mixin's private attributes to choose what is missing. They also cover ``init()``, the comparison
    of two mixins, and authentication with a real API key.
    """

    def test_lazy_account_and_profile_from_user(self):
        """Test that the account and user profile are looked up from the user, when first read."""
        mixin = AccountMixin()
        mixin._user = self.non_admin_user  # pylint: disable=protected-access
        self.assertEqual(mixin.account, self.account)
        self.assertEqual(mixin.user_profile, self.non_admin_user_profile)
        self.assertTrue(mixin.am_ready)
        self.assertTrue(mixin.is_authenticated)

    def test_lazy_profile_from_user_and_account(self):
        mixin = AccountMixin()
        mixin._user = self.non_admin_user  # pylint: disable=protected-access
        mixin._account = self.account  # pylint: disable=protected-access
        self.assertEqual(mixin.user_profile, self.non_admin_user_profile)

    def test_user_from_profile(self):
        mixin = AccountMixin()
        mixin._user_profile = self.user_profile  # pylint: disable=protected-access
        self.assertEqual(mixin.user, self.admin_user)

    def test_setters_are_immutable(self):
        """Test that the account, account number and user can't be changed once they are set."""
        mixin = AccountMixin(user=self.admin_user)
        with self.assertRaises(SmarterBusinessRuleViolationError):
            mixin.user = self.non_admin_user
        self.assertEqual(mixin.account, self.account)
        with self.assertRaises(SmarterBusinessRuleViolationError):
            mixin.account = self.account
        with self.assertRaises(SmarterBusinessRuleViolationError):
            mixin.account_number = self.account.account_number

    def test_setters_to_none(self):
        mixin = AccountMixin()
        mixin.user = None
        mixin.account_number = None
        mixin.account = None
        self.assertIsNone(mixin.user_profile)
        self.assertFalse(mixin.is_authenticated)

    def test_account_setter_with_user(self):
        mixin = AccountMixin()
        mixin._user = self.non_admin_user  # pylint: disable=protected-access
        mixin.account = self.account
        self.assertEqual(mixin.user_profile, self.non_admin_user_profile)

    def test_init(self):
        """``init()`` sets the values that it is given: a user profile, a user and an account, or either one alone."""
        for kwargs, expected in (
            ({"user_profile": self.user_profile}, self.user_profile),
            ({"user": self.non_admin_user, "account": self.account}, self.non_admin_user_profile),
            ({"user": self.non_admin_user}, self.non_admin_user_profile),
        ):
            with self.subTest(kwargs=list(kwargs)):
                mixin = AccountMixin()
                mixin.init(**kwargs)
                self.assertEqual(mixin.user_profile, expected)
        mixin = AccountMixin()
        mixin.init(account=self.account)
        self.assertEqual(mixin.account, self.account)

    def test_account_mixins_are_not_ordered(self):
        """Account mixins compare for equality by user_profile, but have no order."""
        admin = AccountMixin(user_profile=self.user_profile)
        mortal = AccountMixin(user_profile=self.non_admin_user_profile)
        # the test proves that AccountMixin has no order, so mypy rightly refuses the comparison.
        with self.assertRaises(TypeError):
            admin < mortal  # type: ignore[operator]  # pylint: disable=pointless-statement
        self.assertIs(admin.__eq__("not a mixin"), NotImplemented)

    def test_authenticate(self):
        """A valid API key authenticates its user, and an invalid one doesn't."""
        token, key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, name="test_mixins_more", user=self.admin_user
        )
        self.addCleanup(token.delete)
        mixin = AccountMixin()
        self.assertTrue(mixin.authenticate(key.encode()))
        self.assertEqual(mixin.user, self.admin_user)
        self.assertTrue(mixin.authenticate(key.encode()))  # already authenticated
        self.assertFalse(AccountMixin().authenticate(b"not-a-valid-token"))


class TestAccountMixinLookupErrors(TestAccountMixin):
    """
    Test that AccountMixin's account, user and user profile are None if looking one up fails.

    The value may not exist, not be unique, or raise an unexpected error; the cached lookups are patched to produce each
    case. The class also covers ``am_ready``, which is False rather than an error if the check fails.
    :meth:`mixin_with_user` returns a mixin that has a user and nothing else.
    """

    MODULE = "smarter.apps.core.account.mixins.account"

    def mixin_with_user(self) -> AccountMixin:
        mixin = AccountMixin()
        mixin._user = self.non_admin_user  # pylint: disable=protected-access
        return mixin

    def test_account_lookup_errors(self):
        """Test that an account that can't be found, or isn't unique, or a lookup that fails, is None."""
        from unittest.mock import patch  # pylint: disable=import-outside-toplevel

        from smarter.apps.core.account.models import (
            Account,  # pylint: disable=import-outside-toplevel
        )

        for error in (Account.DoesNotExist, Account.MultipleObjectsReturned, RuntimeError("cache down")):
            with self.subTest(error=error), patch(f"{self.MODULE}.get_cached_account_for_user", side_effect=error):
                self.assertIsNone(self.mixin_with_user().account)

    def test_account_without_user_profile(self):
        """Test that an account whose user profile can't be found is None."""
        from unittest.mock import patch  # pylint: disable=import-outside-toplevel

        from smarter.apps.core.account.models import (
            UserProfile,  # pylint: disable=import-outside-toplevel
        )

        with patch.object(UserProfile, "get_cached_object", side_effect=UserProfile.DoesNotExist):
            mixin = self.mixin_with_user()
            self.assertIsNone(mixin.account)

    def test_nothing_to_look_up(self):
        mixin = AccountMixin()
        self.assertIsNone(mixin.account)
        self.assertIsNone(mixin.user)
        self.assertIsNone(mixin.user_profile)
        self.assertFalse(mixin.am_ready)

    def test_user_profile_setter(self):
        """Test that setting the user profile sets the user and account, and that setting None clears them."""
        mixin = AccountMixin()
        mixin.user_profile = None
        self.assertIsNone(mixin._user)  # pylint: disable=protected-access
        self.assertIsNone(mixin._account)  # pylint: disable=protected-access
        mixin.user_profile = self.non_admin_user_profile
        self.assertEqual(mixin.user, self.non_admin_user)
        self.assertEqual(mixin.account, self.account)
        self.assertTrue(mixin.am_ready)

    def test_am_ready_from_user_profile(self):
        """Test that am_ready fills in the user and account from the user profile."""
        mixin = AccountMixin()
        mixin._user_profile = self.non_admin_user_profile  # pylint: disable=protected-access
        self.assertTrue(mixin.am_ready)
        self.assertEqual(mixin._user, self.non_admin_user)  # pylint: disable=protected-access

    def test_am_ready_when_not_ready_or_failing(self):
        """``am_ready`` is False if the superclass isn't ready, or if the check raises."""
        base_class = AccountMixin.__mro__[1]
        mixin = AccountMixin()
        with patch.object(base_class, "ready", new_callable=PropertyMock, return_value=False):
            self.assertFalse(mixin.am_ready)
        for error in (AttributeError("partial"), RuntimeError("boom")):
            with self.subTest(error=type(error).__name__):
                mixin = AccountMixin()
                with (
                    patch.object(base_class, "ready", new_callable=PropertyMock, return_value=True),
                    patch.object(AccountMixin, "user_profile", new_callable=PropertyMock, side_effect=error),
                ):
                    ready = mixin.am_ready
                self.assertFalse(ready)

    def test_authenticate_needs_a_bytes_token(self):
        self.assertFalse(AccountMixin().authenticate("not bytes"))  # type: ignore[arg-type]

    def test_log_ready_status(self):
        AccountMixin(user=self.admin_user).log_ready_status()
