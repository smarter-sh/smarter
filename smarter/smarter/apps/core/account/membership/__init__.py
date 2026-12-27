"""
Account membership: who belongs to an account, and how users and accounts are added and removed.

An account's members are the people of the organization that it stands for: a company's employees, a team, or the
students and the instructor of a class. They come and go. A new colleague joins, a student finishes the course, and a
department gets a new administrator. This package has the code for each of these events, which the management commands,
the APIs and the web console share.

Being a member means having a :class:`~smarter.apps.core.account.models.UserProfile` in the account. One person can be a
member of several accounts, with one profile in each.

- :mod:`~smarter.apps.core.account.membership.members`: an account's admins, users and profiles, the account
  number in a url, and the platform-staff check. This package exports its public names, so that callers import
  them from ``smarter.apps.core.account.membership``.
- :mod:`~smarter.apps.core.account.membership.new_accounts`: creating accounts, with the ``create_account``
  command.
- :mod:`~smarter.apps.core.account.membership.new_users`: adding users to an account, with the ``create_user``
  command.
- :mod:`~smarter.apps.core.account.membership.leave_account`: taking a user out of an account.

The cached lookups of accounts and users, and ``smarter_cached_objects``, are in
:mod:`smarter.apps.core.account.caching`.

A test that replaces a name which ``members`` uses must patch it in
:mod:`smarter.apps.core.account.membership.members`, where it is looked up, not in this package.
"""

from .members import (
    account_number_from_url,
    delete_created_admin_user,
    get_user_profiles_for_account,
    get_users_for_account,
    is_platform_staff,
    set_account_admin,
    valid_resource_owners_for_user,
)

__all__ = [
    "account_number_from_url",
    "delete_created_admin_user",
    "get_user_profiles_for_account",
    "get_users_for_account",
    "is_platform_staff",
    "set_account_admin",
    "valid_resource_owners_for_user",
]
