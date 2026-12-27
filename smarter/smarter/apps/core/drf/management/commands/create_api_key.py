"""
The ``manage.py create_api_key`` command, which creates an API key from the server's command line.

Users issue their API keys in the web console. An administrator needs another way when the console isn't an option, for
example because an installation script needs a key, or because the email with the first administrator's key couldn't be
sent. The command creates a key for any user, and prints its token.

**How it works**

For example, an administrator creates a key for the integration of a customer's website::

    python manage.py create_api_key --account_number 1234-5678-9012 --username myuser --description "website chat"

1. The command finds the account, the user, and the user's profile in that account, in which the key will act.
2. :func:`unused_api_key_name` chooses the key's name, because ``--name`` is omitted. The name is the account number and
   the username in snake_case, with ``_2``, ``_3`` and so on if the user already has a key with that name.
3. The key is created, and the command prints its token, and its ``key_id``, with which ``manage.py add_api_key``
   associates the key with an LLMClient.

**Rules**

- ``--account_number`` or ``--username`` is required. Without a username, the key belongs to an administrator of the
  account. Without an account number, it belongs to the first profile of the user that is found.
- A name that the user has already given to a key is refused, because the CLI and the console find a key by its owner
  and name.
- The token is printed only once, and can't be recovered. The key never expires, and has neither a scope nor allowed
  networks.
"""

from typing import Optional

from django.core.management.base import CommandError

from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.management.lookups import (
    get_account,
    get_user,
    get_user_profile,
)
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.utils import to_snake_case
from smarter.lib.django.management.base import SmarterCommand


def api_key_name_exists(user: User, name: str) -> bool:
    """
    Return True if the user already has an API key with this name.

    :param user: The API key's owner.
    :param name: The name, in snake_case, as API key names are stored.
    :returns: True if one of the user's API keys has this name.
    """
    auth_tokens = SmarterAuthToken.objects.filter(user=user, name=name)
    return auth_tokens.exists()


def unused_api_key_name(user: User, base_name: str) -> str:
    """
    Return the base name in snake_case, suffixed with ``_2``, ``_3``, ... if the user already has an API key with it.

    :param user: The API key's owner.
    :param base_name: The preferred name.
    :returns: A name that none of the user's API keys has.
    """
    name = to_snake_case(base_name)
    counter = 1
    while api_key_name_exists(user, name):
        counter += 1
        name = f"{to_snake_case(base_name)}_{counter}"
    return name


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Creates an API key for a user, and prints its token: ``manage.py create_api_key``.

    An administrator runs it on the server, for example in the platform's container. See the module's docstring for the
    options, and an example. Anyone who can read the command's output has the key, so don't run it where the output is
    recorded.

    It ends with a ``CommandError`` if neither ``--account_number`` nor ``--username`` is given, if the account, the
    user or the user's profile can't be found, or if the user already has a key with the requested name.
    """

    def add_arguments(self, parser):
        """
        Add the command's options, all of which are optional for the parser.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--account_number",
            type=str,
            help="The Smarter account number to which the user belongs. Format: ####-####-####",
        )
        parser.add_argument("--username", type=str, help="The username of the api key owner")
        parser.add_argument("--description", type=str, help="Optional brief text description for the api key")
        parser.add_argument(
            "--name",
            type=str,
            help="Optional name for the api key. Defaults to <account_number>.<username>, with a numeric suffix if taken.",
        )

    def handle(self, *args, **options):
        """
        Create the API key, and print its token.

        :param args: Unused.
        :param options: ``account_number``, ``username``, ``description`` and ``name``.
        :raises CommandError: If the owner can't be determined, or already has an API key with the requested name.
        """
        self.handle_begin()

        account_number = options["account_number"]
        username = options["username"]
        description = options["description"]
        requested_name = options.get("name")

        if not account_number and not username:
            raise CommandError("Provide an --account_number, a --username, or both.")

        account: Optional[Account] = get_account(account_number=account_number) if account_number else None
        if username:
            user = get_user(username)
            if account:
                user_profile = get_user_profile(f"username {username}", account=account, user=user)
            else:
                first_profile = UserProfile.objects.filter(user=user).first()
                if not first_profile:
                    raise CommandError(f"The user {username} doesn't belong to an account.")
                user_profile = first_profile
            account = user_profile.account
        else:
            # without a username, the account number was given, and get_account() found it.
            if account is None:
                raise CommandError(f"There is no account with the account number {account_number}.")
            user = get_cached_admin_user_for_account(account=account)
            if not user:
                raise CommandError(f"Account {account_number} has no admin user. Add --username to choose the owner.")
            user_profile = get_user_profile(f"username {user.username}", account=account, user=user)

        if requested_name:
            name = to_snake_case(requested_name)
            if api_key_name_exists(user, name):
                raise CommandError(f"The user {user.username} already has an API key named {name}.")
        else:
            name = unused_api_key_name(user, f"{account.account_number}.{user.username}")

        auth_token, token_key = SmarterAuthToken.objects.create(
            user_profile=user_profile,
            name=name,
            user=user,
            description=description,
        )  # type: ignore[assignment]
        self.handle_completed_success(
            msg=f"Created API key {auth_token.name} for account {account.account_number} and user {user.username}"
        )
        self.stdout.write(self.style.SUCCESS("*" * 80))
        self.stdout.write(self.style.SUCCESS(f"API key: {token_key}"))
        self.stdout.write(self.style.SUCCESS("*" * 80))
        self.stdout.write(
            self.style.WARNING(
                "This API key is only displayed once and cannot be recovered if lost. Store it in a secure location."
            )
        )
        self.stdout.write(
            self.style.NOTICE(
                f"To associate this key with a LLMClient, run `manage.py add_api_key` and pass this key_id: {auth_token.key_id}"
            )
        )
