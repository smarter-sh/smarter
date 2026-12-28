# pylint: disable=W0613,R0914
"""
``manage.py create_plugin``: create a plugin from a manifest file.

It runs as the user that ``--username`` names, in the account that ``--account_number`` names.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.controller import (
    SAM_MAP,
    PluginController,
)
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.core.account.caching import get_cached_user_for_username
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType


# pylint: disable=E1101
class Command(SmarterCommand):
    """Create a plugin from the YAML manifest that ``--file_path`` names."""

    def add_arguments(self, parser):
        """
        Add arguments to the command.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--account_number", type=str, required=True, help="Account number that will own the new plugin."
        )
        parser.add_argument("--username", type=str, required=True, help="The user that will own the new plugin.")
        parser.add_argument(
            "--file_path", type=str, required=True, help="The local file system path to a plugin YAML file"
        )

    def _get_user(self, username: str) -> Optional[User]:
        """
        Return the user with the given username.

        :param username: The user's username.
        :returns: The user.
        :raises SystemExit: Through :meth:`handle_completed_failure`, if there is no such user.
        """
        try:
            user = get_cached_user_for_username(username=username)
            if user is None:
                raise User.DoesNotExist(f"User with username {username} does not exist.")
        except User.DoesNotExist as e:
            self.handle_completed_failure(e, f"User {username} does not exist.")
            raise
        return user

    def _get_account(self, account_number: Optional[str]) -> Optional[Account]:
        """
        Return the account with the given account number.

        :param account_number: The account's number.
        :returns: The account.
        :raises SystemExit: Through :meth:`handle_completed_failure`, if there is no such account.
        """
        try:
            account = Account.get_cached_object(invalidate=False, account_number=account_number)  # type: ignore[assignment]
            if account is None:
                raise Account.DoesNotExist(f"Account with account number {account_number} does not exist.")
        except Account.DoesNotExist as e:
            self.handle_completed_failure(e, f"Account {account_number} does not exist.")
            raise
        return account

    def _get_user_profile(self, user: Optional[User], account: Optional[Account]) -> UserProfile:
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
            self.handle_completed_failure(e, f"UserProfile for {user} and {account} does not exist.")
            raise
        return user_profile

    def _read_plugin_manifest(self, file_path: Optional[str]) -> tuple[SmarterDictType, str]:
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
            self.handle_completed_failure(e, f"manage.py create_plugin. {file_path} is not a valid manifest.")
            raise

        kind = data.get("kind")
        if kind not in SAM_MAP:
            err = SmarterValueError(f"{file_path} is not a plugin manifest.")
            self.handle_completed_failure(err, f"manage.py create_plugin. {file_path} is not a plugin manifest.")
            raise err
        return data, kind

    def handle(self, *args, **options):
        """Create the plugin."""
        self.handle_begin()
        account_number: Optional[str] = options["account_number"]
        file_path: Optional[str] = options["file_path"]
        username: Optional[str] = options["username"]

        account: Optional[Account]
        user: Optional[User] = None

        self.stdout.write(f"manage.py create_plugin: account_number: {account_number} file_path: {file_path}")

        if username:
            user = self._get_user(username)

        account = self._get_account(account_number)
        user_profile = self._get_user_profile(user, account)
        data, kind = self._read_plugin_manifest(file_path)

        plugin_class = SAM_MAP[kind]
        manifest = plugin_class.model_validate(data)
        self.stdout.write(f"Creating {plugin_class.__name__} {manifest.metadata.name} for account {account}...")
        controller = PluginController(user_profile=user_profile, manifest=manifest)  # type: ignore
        plugin = controller.obj

        if isinstance(plugin, PluginBase) and plugin.ready:
            self.handle_completed_success(msg=f"Plugin {plugin.name} created successfully.")
        else:
            self.handle_completed_failure(None, "Encountered an error while attempting to create the plugin.")
