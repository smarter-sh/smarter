"""Test whose records a user may see in a usage report, :mod:`smarter.apps.core.account.reports.scope`."""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.reports.scope import usage_scope
from smarter.lib.unittest.base_classes import SmarterTestBase


def profile(is_superuser: bool) -> MagicMock:
    """Return a mock of a user profile whose user is, or isn't, a superuser."""
    retval = MagicMock()
    retval.user.is_superuser = is_superuser
    return retval


class TestUsageScope(SmarterTestBase):
    """
    Test whose usage a report shows: everyone's, an account's, or the user's own.

    A superuser sees everyone's, an account administrator that of their account, and any other user their own. The
    profiles are mocks, and ``user_administers_account()`` is patched, so nothing is read from the database.
    """

    def test_superuser(self):
        with patch("smarter.apps.core.account.reports.scope.user_administers_account", return_value=False):
            self.assertEqual(usage_scope(profile(is_superuser=True)), "all")

    def test_account_administrator(self):
        with patch("smarter.apps.core.account.reports.scope.user_administers_account", return_value=True):
            self.assertEqual(usage_scope(profile(is_superuser=False)), "account")

    def test_anyone_else(self):
        with patch("smarter.apps.core.account.reports.scope.user_administers_account", return_value=False):
            self.assertEqual(usage_scope(profile(is_superuser=False)), "own")
