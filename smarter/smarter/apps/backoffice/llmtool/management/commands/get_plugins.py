# pylint: disable=W0613
"""
``manage.py get_plugins``: list the plugins of a user.

It runs as the user that ``--username`` names, in the account that ``--account_number`` names.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.plugin.utils import Plugins
from smarter.apps.core.account.caching import get_cached_user_for_username
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.manifest.enum import SAMKeys


# pylint: disable=E1101
class Command(SmarterCommand):
    """List the plugins of a user."""

    def add_arguments(self, parser):
        """
        Add arguments to the command.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "-a", "--account_number", type=str, required=True, help="Account number that owns the plugins."
        )
        parser.add_argument("-u", "--username", type=str, required=True, help="user that owns the plugins.")

    def handle(self, *args, **options):
        """Delete the plugin."""
        self.handle_begin()

        account_number = options["account_number"]
        username = options["username"]

        account: Optional[Account] = None
        user: Optional[User] = None

        try:
            user = get_cached_user_for_username(username=username)
            if user is None:
                raise User.DoesNotExist(f"User with username {username} does not exist.")
        except User.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py retrieve_plugin: User {username} does not exist.",
            )
            raise

        try:
            account = Account.get_cached_object(account_number=account_number)
            if account is None:
                raise Account.DoesNotExist(f"Account with account number {account_number} does not exist.")
        except Account.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py retrieve_plugin: Account {account_number} does not exist.",
            )
            raise

        try:
            UserProfile.get_cached_object(user=user, account=account)  # type: ignore
        except UserProfile.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py retrieve_plugin: UserProfile for {user} and {account} does not exist.",
            )
            raise

        plugins = Plugins(user=user, account=account)  # type: ignore
        retval = [
            {"id": plugin[SAMKeys.STATUS.value]["id"], "name": plugin[SAMKeys.METADATA.value]["name"]}
            for plugin in plugins.data
        ]
        print(retval)
        self.handle_completed_success()
