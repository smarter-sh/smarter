"""Test whose records a user may see in a usage report, :mod:`smarter.apps.core.account.reports.scope`."""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.reports.scope import usage_scope
from smarter.lib.unittest.base_classes import SmarterTestBase


def profile(is_superuser: bool) -> MagicMock:
    """A user profile whose user is, or isn't, a superuser."""
    retval = MagicMock()
    retval.user.is_superuser = is_superuser
    return retval


class TestUsageScope(SmarterTestBase):
    """A superuser sees everyone's, an account administrator their account's, and anyone else their own."""

    def test_superuser(self):
        with patch("smarter.apps.core.account.reports.scope.user_administers_account", return_value=False):
            self.assertEqual(usage_scope(profile(is_superuser=True)), "all")

    def test_account_administrator(self):
        with patch("smarter.apps.core.account.reports.scope.user_administers_account", return_value=True):
            self.assertEqual(usage_scope(profile(is_superuser=False)), "account")

    def test_anyone_else(self):
        with patch("smarter.apps.core.account.reports.scope.user_administers_account", return_value=False):
            self.assertEqual(usage_scope(profile(is_superuser=False)), "own")
