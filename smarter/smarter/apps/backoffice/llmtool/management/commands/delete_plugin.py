"""
``manage.py delete_plugin``: delete a plugin by name.

It runs as the user that ``--username`` names, in the account that ``--account_number`` names.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.caching import get_cached_user_for_username
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """Delete the plugin that ``--name`` names, and its data."""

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
                f"manage.py delete_plugin: User {username} does not exist.",
            )
            raise
        return user

    def _get_account(self, account_number: str) -> Account:
        """
        Return the account with the given account number.

        :param account_number: The account's number.
        :returns: The account.
        :raises Account.DoesNotExist: If there is no such account.
        """
        try:
            account = Account.get_cached_object(invalidate=False, account_number=account_number)  # type: ignore[assignment]
            if account is None:
                raise Account.DoesNotExist(f"Account with account number {account_number} does not exist.")
        except Account.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py delete_plugin: Account {account_number} does not exist.",
            )
            raise
        return account

    def _get_user_profile(self, user: User, account: Account) -> UserProfile:
        """
        Return the user profile of the user in the account.

        :param user: The user.
        :param account: The account.
        :returns: The user profile.
        :raises UserProfile.DoesNotExist: If there is no such user profile.
        """
        try:
            user_profile = UserProfile.get_cached_object(user=user, account=account)  # type: ignore
        except UserProfile.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py delete_plugin: UserProfile for {user} and {account} does not exist.",
            )
            raise
        return user_profile

    def handle(self, *args, **options):
        """Delete the plugin."""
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
        self.stdout.write(f"manage.py delete_plugin: Retrieving plugin {name} for user profile {user_profile}")

        try:
            plugin_meta = PluginMeta.objects.get(name=options["name"], user_profile=user_profile)  # type: ignore
        except PluginMeta.DoesNotExist:
            self.stdout.write(f"manage.py delete_plugin: Did not find a plugin named {name} for {user_profile}")
            return

        controller = PluginController(user_profile=user_profile, plugin_meta=plugin_meta)  # type: ignore
        plugin = controller.obj
        if not plugin:
            self.handle_completed_failure(
                None,
                f"Plugin {name} does not exist.",
            )
            raise ValueError(f"Plugin {name} does not exist.")
        plugin.delete()
        self.handle_completed_success(msg=f"Plugin {name} has been deleted.")
