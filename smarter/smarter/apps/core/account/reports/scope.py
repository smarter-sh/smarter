"""Whose records a user may see in a usage report: everyone's, their account's, or their own."""

from smarter.apps.core.account.models import UserProfile, user_administers_account
from smarter.lib.reports.contract import UsageScope


def usage_scope(user_profile: UserProfile) -> UsageScope:
    """
    Whose records a user may see in a usage report.

    :param user_profile: The user's profile in the account that they are signed in to.
    :returns: ``all`` for a superuser, ``account`` for an account administrator, else ``own``.
    """
    user = user_profile.user
    if user.is_superuser:
        return "all"
    if user_administers_account(user, user_profile):
        return "account"
    return "own"


__all__ = ["UsageScope", "usage_scope"]
