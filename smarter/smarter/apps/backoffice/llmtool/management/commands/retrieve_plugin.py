"""
``manage.py retrieve_plugin``: print a plugin as JSON.

It runs as the user that ``--username`` names, in the account that ``--account_number`` names.
"""

from typing import Optional

from django.core.exceptions import MultipleObjectsReturned

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.caching import get_cached_user_for_username
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """Print the plugin that ``--name`` names, as JSON."""

    def add_arguments(self, parser):
        """
        Add arguments to the command.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, required=True, help="Account number that owns the plugin.")
        parser.add_argument("--username", type=str, required=True, help="The user that owns the plugin.")
        parser.add_argument("--name", type=str, required=True, help="The name of the plugin to retrieve.")

    def _get_user(self, username: str) -> User:
        """
        Return the user with the given username.

        :param username: The user's username.
        :returns: The user.
        :raises User.DoesNotExist: If there is no such user.
        """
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
        return user

    def _get_account(self, account_number: str) -> Optional[Account]:
        """
        Return the account with the given account number.

        :param account_number: The account's number.
        :returns: The account.
        :raises SystemExit: Through :meth:`handle_completed_failure`, if there is no such account.
        """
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
        return account

    def _get_user_profile(self, user: User, account: Optional[Account]) -> Optional[UserProfile]:
        """
        Return the user profile of the user in the account.

        :param user: The user.
        :param account: The account.
        :returns: The user profile.
        :raises SystemExit: Through :meth:`handle_completed_failure`, if there is no such user profile.
        """
        try:
            user_profile = UserProfile.get_cached_object(user=user, account=account)  # type: ignore
        except UserProfile.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py retrieve_plugin: UserProfile for {user} and {account} does not exist.",
            )
            raise
        return user_profile

    def _get_plugin_meta(
        self,
        name: str,
        account: Optional[Account],
        account_number: str,
        user_profile: Optional[UserProfile],
    ) -> Optional[PluginMeta]:
        """
        Return the account's plugin with the given name, or the user's, if the account has several.

        :param name: The plugin's name.
        :param account: The account that owns the plugin.
        :param account_number: The account's number, for the error message.
        :param user_profile: The user profile whose plugin to return, if the account has several with the name.
        :returns: The plugin's PluginMeta.
        :raises SystemExit: Through :meth:`handle_completed_failure`, if there is no such plugin.
        """
        try:
            plugin_meta = PluginMeta.objects.get(name=name, user_profile__account=account)
        except MultipleObjectsReturned:
            try:
                plugin_meta = PluginMeta.objects.get(name=name, user_profile=user_profile)
            except PluginMeta.DoesNotExist as e2:
                self.handle_completed_failure(
                    e2,
                    f"manage.py retrieve_plugin: Multiple plugins named {name} exist for account {account_number}, but none for user {user_profile}.",
                )
                raise
        except PluginMeta.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py retrieve_plugin: Plugin {name} does not exist.",
            )
            raise
        return plugin_meta

    def handle(self, *args, **options):
        """Retrieve the plugin."""
        self.handle_begin()

        account_number = options["account_number"]
        username = options["username"]
        name = options["name"]

        account: Optional[Account] = None
        plugin_meta: Optional[PluginMeta] = None
        user: Optional[User] = None
        user_profile: Optional[UserProfile] = None

        user = self._get_user(username)
        account = self._get_account(account_number)
        user_profile = self._get_user_profile(user, account)

        self.stdout.write(f"manage.py retrieve_plugin: Retrieving plugin {name} for account {account}")
        plugin_meta = self._get_plugin_meta(name, account, account_number, user_profile)

        controller = PluginController(user_profile=user_profile, plugin_meta=plugin_meta)  # type: ignore
        plugin = controller.obj
        if not plugin:
            self.handle_completed_failure(
                None,
                f"Plugin {name} does not exist.",
            )
            raise ValueError(f"Plugin {name} does not exist.")
        print(plugin.data)
        self.handle_completed_success()
