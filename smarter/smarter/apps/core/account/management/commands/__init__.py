"""
The ``manage.py`` commands of the Account app: accounts, users, contacts, emails and upkeep from the server's shell.

An operator uses them when the web console isn't an option, for example in a script that sets up a platform. Django
finds a command by the name of its module. ``manage.py <command> --help`` lists its options.

**Accounts and users**

- :mod:`~smarter.apps.core.account.management.commands.create_account` creates or updates an account.
- :mod:`~smarter.apps.core.account.management.commands.get_accounts` prints the accounts, with their numbers.
- :mod:`~smarter.apps.core.account.management.commands.create_user` creates or updates a user of an account.
- :mod:`~smarter.apps.core.account.management.commands.merge_duplicate_users` merges the users that share an email
  address.

The web console's Add New Account and Add New User pages run ``create_account`` and ``create_user`` too, and so does the
REST API's batch creation of users, so all of them follow the same rules. See
:mod:`smarter.apps.core.account.membership`.

**Contacts and emails**

- :mod:`~smarter.apps.core.account.management.commands.add_account_contact` and
  :mod:`~smarter.apps.core.account.management.commands.delete_account_contact` change who receives an account's emails.
- :mod:`~smarter.apps.core.account.management.commands.send_welcome_email` and
  :mod:`~smarter.apps.core.account.management.commands.send_slack_invitation_email` send one email immediately.

**Upkeep**

- :mod:`~smarter.apps.core.account.management.commands.aggregate_charges` adds up the open charges now, instead of at
  the next scheduled time.
- :mod:`~smarter.apps.core.account.management.commands.reset_cache` deletes everything in Django's default cache.

**For developers**

- :mod:`~smarter.apps.core.account.management.commands.export_account_reports_schema` and
  :mod:`~smarter.apps.core.account.management.commands.export_resource_usage_schema` write the JSON Schemas from which
  the web console generates its TypeScript types.
"""
