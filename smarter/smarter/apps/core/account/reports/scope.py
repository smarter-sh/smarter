"""
Report scope: the rule that decides whose records a user may see in a usage report.

Usage reports contain the activity of individual people, so what a report includes depends on who reads it. Every report
calls :func:`usage_scope` first, and then restricts its queries to the scope that the function returns:

- ``all``: every account's records, for a superuser;
- ``account``: the records of the user's own account, for an administrator of the account;
- ``own``: only the user's own records, for everyone else.

The functions that apply a scope to a query are :func:`~smarter.apps.core.account.reports.charges.visible_charges`,
:func:`~smarter.apps.core.account.reports.entries.visible_entries` and
:func:`~smarter.apps.core.account.reports.users.visible_profiles`. Each report also returns its scope, so that the web
console can state what the figures include.
"""

from smarter.apps.core.account.models import UserProfile, user_administers_account
from smarter.lib.reports.contract import UsageScope


def usage_scope(user_profile: UserProfile) -> UsageScope:
    """
    Return the scope of the records that a user may see in a usage report.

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
