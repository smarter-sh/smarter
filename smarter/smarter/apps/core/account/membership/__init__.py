"""
Who belongs to an account: its users and admins, creating accounts and adding users, and leaving an account.

- :mod:`~smarter.apps.core.account.membership.members`: an account's admins, users and profiles, the account
  number in a url, and the platform-staff check. Its public names are exported here, so that callers import
  them from ``smarter.apps.core.account.membership``.
- :mod:`~smarter.apps.core.account.membership.new_accounts`: creating accounts, with the ``create_account``
  command.
- :mod:`~smarter.apps.core.account.membership.new_users`: adding users to an account, with the ``create_user``
  command.
- :mod:`~smarter.apps.core.account.membership.leave_account`: taking a user out of an account.

The cached lookups of accounts and users, and ``smarter_cached_objects``, are in
:mod:`smarter.apps.core.account.caching`.

Patch a name where it is looked up: a test that changes how ``members`` behaves inside patches
:mod:`smarter.apps.core.account.membership.members`, not this package.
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
