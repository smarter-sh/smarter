# pylint: disable=W0613
"""
``manage.py update_plugin``: update a plugin from a manifest file.

It runs as the user that ``--username`` names, in the account that ``--account_number`` names.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.controller import PLUGIN_MAP, SAM_MAP
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.caching import get_cached_user_for_username
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType


# pylint: disable=E1101
class Command(SmarterCommand):
    """Update a plugin from the YAML manifest that ``--file_path`` names."""

    def add_arguments(self, parser):
        """
        Add arguments to the command.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, required=True, help="Account number that owns the plugin.")
        parser.add_argument("--username", type=str, required=True, help="The user that owns the plugin.")
        parser.add_argument("--file_path", type=str, required=True, help="The path to the plugin YAML file")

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
                f"manage.py update_plugin: User {username} does not exist.",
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
            account = Account.get_cached_object(account_number=account_number)
            if account is None:
                raise Account.DoesNotExist(f"Account with account number {account_number} does not exist.")
        except Account.DoesNotExist as e:
            self.handle_completed_failure(
                e,
                f"manage.py update_plugin: Account {account_number} does not exist.",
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
                f"manage.py update_plugin: UserProfile for {user} and {account} does not exist.",
            )
            raise
        return user_profile

    def _read_plugin_manifest(self, file_path: str) -> tuple[SmarterDictType, str]:
        """
        Read the plugin manifest in the file, and check that it is a plugin's.

        :param file_path: The path of the manifest file.
        :returns: The manifest, as a dict, and its kind.
        :raises SAMValidationError: If the file is not a valid manifest.
        :raises SmarterValueError: If the manifest's kind is not a plugin's.
        """
        try:
            data = read_manifest_file(str(file_path))
        except SAMValidationError as e:
            self.handle_completed_failure(e, f"manage.py update_plugin: {file_path} is not a valid manifest.")
            raise
        kind = data.get("kind")
        if kind not in SAM_MAP:
            err = SmarterValueError(f"{file_path} is not a plugin manifest.")
            self.handle_completed_failure(err, f"manage.py update_plugin: {file_path} is not a plugin manifest.")
            raise err
        return data, kind

    def handle(self, *args, **options):
        """Update the plugin."""
        self.handle_begin()

        account_number = options["account_number"]
        username = options["username"]
        file_path = options["file_path"]

        account: Optional[Account] = None
        user: Optional[User] = None
        user_profile: Optional[UserProfile] = None

        user = self._get_user(username)
        account = self._get_account(account_number)
        user_profile = self._get_user_profile(user, account)

        data, kind = self._read_plugin_manifest(file_path)
        manifest = SAM_MAP[kind].model_validate(data)
        if not PluginMeta.objects.filter(name=manifest.metadata.name, user_profile=user_profile).exists():
            err = SmarterValueError(f"Plugin {manifest.metadata.name} does not exist for {user_profile}.")
            self.handle_completed_failure(err, f"manage.py update_plugin: {err}")
            raise err

        # a PluginController prefers the stored PluginMeta to the manifest, so
        # the plugin is instantiated from the manifest, which updates it.
        plugin = PLUGIN_MAP[kind](manifest=manifest, user_profile=user_profile)  # type: ignore[call-arg]

        if plugin and plugin.ready:
            print(plugin.to_json())
        else:
            self.handle_completed_failure(
                None,
                "manage.py update_plugin: Plugin is not ready after update.",
            )
            return
        self.handle_completed_success(msg=f"Plugin {plugin.name} updated successfully.")
