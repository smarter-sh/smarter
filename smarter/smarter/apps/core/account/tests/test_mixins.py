"""Test AccountMixin's constructor, properties and methods."""

from unittest import mock

from rest_framework.exceptions import AuthenticationFailed

from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.platform.api.token_authentication import (
    SmarterAnonymousUser,
    SmarterTokenAuthentication,
)
from smarter.common.exceptions import SmarterBusinessRuleViolationError
from smarter.lib import logging

from .factories import (
    mortal_user_factory,
)
from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)


class TestAccountMixinInit(TestAccountMixin):
    """
    Test each way to create an AccountMixin: with a user, an account, a profile, an account number or a request.

    Whatever the mixin is given, it finds the values that are missing. It also reports whether its user administers the
    account. The users are the test account's.
    """

    def test_init_with_user(self):
        mixin = AccountMixin(user=self.admin_user)
        self.assertEqual(mixin.user, self.admin_user)
        self.assertIsInstance(mixin.account, Account)
        self.assertIsInstance(mixin.user_profile, UserProfile)
        self.assertTrue(mixin.am_ready)

    def test_administers_account(self):
        """A user administers the account as staff, or by the account admin role of their own profile."""
        self.assertTrue(AccountMixin(user_profile=self.user_profile).administers_account)
        member = UserProfile.objects.get(pk=self.non_admin_user_profile.pk)
        self.assertFalse(AccountMixin(user_profile=member).administers_account)
        member.is_account_admin = True
        self.assertTrue(AccountMixin(user_profile=member).administers_account)
        self.assertFalse(AccountMixin().administers_account)

    def test_init_with_account(self):
        mixin = AccountMixin(account=self.account)
        self.assertEqual(mixin.account, self.account)
        self.assertIsInstance(mixin.account, Account)

    def test_init_with_user_profile(self):
        mixin = AccountMixin(user_profile=self.user_profile)
        self.assertEqual(mixin.user_profile, self.user_profile)
        self.assertEqual(mixin.user, self.user_profile.user)
        self.assertEqual(mixin.account, self.user_profile.account)

    def test_init_with_account_number(self):
        mixin = AccountMixin(account_number=self.account.account_number)
        self.assertEqual(mixin.account.account_number, self.account.account_number)  # type: ignore[union-attr]

    def test_init_with_request_object(self):
        request = mock.Mock()
        request.headers = {"Authorization": ""}
        request.user = self.admin_user
        request.build_absolute_uri.return_value = "http://test/"
        mixin = AccountMixin(request=request)
        self.assertEqual(mixin.user, self.admin_user)


class TestAccountMixinProperties(TestAccountMixin):
    """
    Test AccountMixin's properties, which can be set once and then not changed.

    Setting a second user, account number or user profile, or None, is a SmarterBusinessRuleViolationError.
    :attr:`mixin` is the admin user's; the tests compare it with a new mixin, which is empty and not ready.
    """

    def setUp(self):
        super().setUp()
        self.mixin = AccountMixin(user=self.admin_user)

    def test_account_setter_and_getter(self):
        mixin = AccountMixin()
        mixin.account = self.account
        self.assertEqual(mixin.account, self.account)

    def test_account_number_setter_and_getter(self):
        mixin = AccountMixin()
        mixin.account_number = self.account.account_number
        self.assertEqual(mixin.account.account_number, self.account.account_number)  # type: ignore

        # resolve self.mixin's account, which is lazily set from its user
        self.assertEqual(self.mixin.account, self.account)
        with self.assertRaises(SmarterBusinessRuleViolationError):
            self.mixin.account_number = self.account.account_number

        with self.assertRaises(SmarterBusinessRuleViolationError):
            self.mixin.account_number = None

    def test_user_setter_and_getter(self):
        with self.assertRaises(SmarterBusinessRuleViolationError):
            self.mixin.user = self.non_admin_user

        with self.assertRaises(SmarterBusinessRuleViolationError):
            self.mixin.user = None

        mixin = AccountMixin()
        mixin.user = self.admin_user
        self.assertEqual(mixin.user, self.admin_user)
        self.assertEqual(mixin.account, self.account)
        self.assertEqual(mixin.user_profile, self.user_profile)

    def test_user_profile_setter_and_getter(self):
        with self.assertRaises(SmarterBusinessRuleViolationError):
            self.mixin.user_profile = self.non_admin_user_profile

        with self.assertRaises(SmarterBusinessRuleViolationError):
            self.mixin.user_profile = None

    def test_is_accountmixin_ready(self):
        self.assertTrue(self.mixin.am_ready)
        mixin = AccountMixin()
        self.assertFalse(mixin.am_ready)

    def test_ready_and_ready_state(self):
        self.assertTrue(self.mixin.ready)
        self.assertEqual(self.formatted_state_ready, self.mixin.ready_state)

        mixin = AccountMixin()
        self.assertFalse(mixin.am_ready)
        self.assertEqual(self.formatted_state_not_ready, mixin.ready_state)

    def test_is_authenticated(self):
        self.assertTrue(self.mixin.is_authenticated)
        mixin = AccountMixin()
        self.assertFalse(mixin.is_authenticated)


class TestAccountMixinMethods(TestAccountMixin):
    """
    Test AccountMixin's JSON, authentication, comparison and logging.

    An API key that isn't valid leaves an anonymous user; the authentication is patched to fail. Two mixins can be
    compared for equality, but not by order. :attr:`mixin` is the admin user's.
    """

    def setUp(self):
        super().setUp()
        self.mixin = AccountMixin(user=self.admin_user)

    def test_basic_init(self):
        self.assertEqual(self.mixin.user, self.admin_user)
        self.assertIsInstance(self.mixin.account, Account)
        self.assertEqual(self.mixin.account, self.account)
        self.assertIsInstance(self.mixin.user_profile, UserProfile)
        self.assertEqual(self.mixin.user_profile, self.user_profile)

    def test_to_json(self):
        data = self.mixin.to_json()
        logger.debug("to_json: %s", logging.SmarterFormattedText.json(data))
        self.assertTrue(data.get("am_ready", False))
        self.assertIsInstance(data, dict)
        self.assertIsInstance(data.get("account"), dict)
        self.assertEqual(data["account"]["accountNumber"], self.account.account_number)
        self.assertEqual(data["user"]["username"], self.admin_user.username)
        self.assertIsInstance(data["userProfile"]["user"], dict)

    def test_authenticate_failure(self):
        with mock.patch.object(
            SmarterTokenAuthentication, "authenticate_credentials", side_effect=AuthenticationFailed
        ):
            mixin = AccountMixin()
            result = mixin.authenticate(b"invalidtoken")
            self.assertFalse(result)
            self.assertIsInstance(mixin.user, SmarterAnonymousUser)

    def test_log_account_mixin_ready_status(self):
        # Should not raise
        self.mixin._am_log_ready_status()
        mixin = AccountMixin()
        mixin._am_log_ready_status()

    def test_comparisons(self):
        mixin2 = AccountMixin(user=self.non_admin_user)
        self.assertNotEqual(self.mixin, mixin2)
        self.assertTrue(self.mixin != mixin2)
        self.assertTrue(self.mixin == self.mixin)
        # AccountMixin has no meaningful order, so ordering raises TypeError, and mypy rightly refuses it.
        with self.assertRaises(TypeError):
            self.mixin <= self.mixin  # type: ignore[operator]  # pylint: disable=pointless-statement
        with self.assertRaises(TypeError):
            self.mixin < mixin2  # type: ignore[operator]  # pylint: disable=pointless-statement

    def test_hash(self):
        self.assertIsInstance(hash(self.mixin), int)

    def test_str_and_repr(self):
        s = str(self.mixin)
        r = repr(self.mixin)
        self.assertIsInstance(s, str)
        self.assertIsInstance(r, str)
        self.assertIn("user_profile", s)
        self.assertIn("user_profile", r)

    def test_accountmixin_formatted_class_name(self):
        prefix = self.mixin._am_formatted_class_name
        name = self.mixin.formatted_class_name
        self.assertIsInstance(prefix, str)
        self.assertIsInstance(name, str)

    def test_accountmixin_ready_state(self):
        state = self.mixin._am_ready_state
        self.assertIsInstance(state, str)
        mixin = AccountMixin()
        state2 = mixin._am_ready_state
        self.assertIsInstance(state2, str)

    def test_set_account_with_invalid_user_profile(self):
        # Should raise if user is not associated with account
        # the non-admin user is in self.account too, so use a user in another account
        other_user, other_account, _ = mortal_user_factory()
        # not factory_account_teardown(), which deletes every test profile, this class's fixtures too.
        self.addCleanup(other_account.delete)
        self.addCleanup(other_user.delete)
        mixin = AccountMixin(user=self.admin_user)
        with self.assertRaises(SmarterBusinessRuleViolationError):
            mixin.account = other_account
