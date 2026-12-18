"""
Account utilities.

- :mod:`smarter.apps.account.utils.accounts`: an account's admins, users and profiles, the account number in
  a url, and the platform-staff check. Its public names are exported here, so that callers import them
  from ``smarter.apps.account.utils``.
- :mod:`smarter.apps.account.utils.hierarchy`: the account hierarchy, and the resources that it shares.
- :mod:`smarter.apps.account.utils.data_export`: Download My Data, a zip file of the manifests of every
  resource that a user owns.
- :mod:`smarter.apps.account.utils.new_accounts`: creating accounts, with the ``create_account`` command.
- :mod:`smarter.apps.account.utils.new_users`: adding users to an account, with the ``create_user`` command.
- :mod:`smarter.apps.account.utils.journal_backfill`: a one-off data migration, the charges of the journaled
  prompts that no usage report could attribute, for ``manage.py migrations_backfill_journal_charges``.

``hierarchy``, ``data_export``, ``new_accounts``, ``new_users`` and ``journal_backfill`` are imported by their own module paths, not from here. The cached lookups
of accounts and users, and ``smarter_cached_objects``, are in :mod:`smarter.apps.account.caching`.

Patch a name where it is looked up: a test that changes how ``accounts`` behaves inside patches
:mod:`smarter.apps.account.utils.accounts`, not this package.
"""

from smarter.apps.account.utils.accounts import (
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
