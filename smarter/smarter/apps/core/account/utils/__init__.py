"""
Account utilities.

- :mod:`smarter.apps.core.account.utils.accounts`: an account's admins, users and profiles, the account number in
  a url, and the platform-staff check. Its public names are exported here, so that callers import them
  from ``smarter.apps.core.account.utils``.
- :mod:`smarter.apps.core.account.utils.hierarchy`: the account hierarchy, and the resources that it shares.
- :mod:`smarter.apps.core.account.utils.data_export`: Download My Data, a zip file of the manifests of every
  resource that a user owns.
- :mod:`smarter.apps.core.account.utils.new_accounts`: creating accounts, with the ``create_account`` command.
- :mod:`smarter.apps.core.account.utils.new_users`: adding users to an account, with the ``create_user`` command.

``hierarchy``, ``data_export``, ``new_accounts`` and ``new_users`` are imported by their own module paths, not from here. The cached lookups
of accounts and users, and ``smarter_cached_objects``, are in :mod:`smarter.apps.core.account.caching`.

Patch a name where it is looked up: a test that changes how ``accounts`` behaves inside patches
:mod:`smarter.apps.core.account.utils.accounts`, not this package.
"""

from smarter.apps.core.account.utils.accounts import (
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
