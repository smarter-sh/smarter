"""The ``add_api_key`` command, which makes an LLMClient require an API key."""

from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAPIKey
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Assign an existing API key to an LLMClient.

    An LLMClient with at least one active API key only accepts authenticated requests. The key is identified by its
    public ``key_id``, and must belong to the same account as the LLMClient. The LLMClient is identified by its account
    number and name. Assigning the same key again changes nothing.

    .. code-block:: console

        python manage.py add_api_key --account_number 3141-5926-5359 --key_id <key id> --name example
    """

    def add_arguments(self, parser):
        """
        Add the ``--account_number``, ``--key_id`` and ``--name`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--account_number",
            type=str,
            help="The Smarter account number to which the user belongs. Format: ####-####-####",
        )
        parser.add_argument("--key_id", type=str, help="an api key id in UUID format")
        parser.add_argument("--name", type=str, help="The name (ie subdomain) of the llmclient")

    def handle(self, *args, **options):
        """
        Assign the API key to the LLMClient, and log whether it was already assigned.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options: ``account_number``, ``key_id`` and ``name``.
        :raises SmarterAuthToken.DoesNotExist: If there is no such API key.
        :raises Account.DoesNotExist: If there is no such account.
        :raises LLMClient.DoesNotExist: If the account has no LLMClient with this name.
        :raises SystemExit: With status 1, if the API key belongs to another account.
        """
        self.handle_begin()

        account_number = options["account_number"]
        key_id = options["key_id"]
        name = options["name"]

        api_key = SmarterAuthToken.objects.get(key_id=key_id)
        account = Account.objects.get(account_number=account_number)
        llmclient = LLMClient.objects.get(user_profile__account=account, name=name)
        if api_key.user_profile.account != account:
            error = CommandError(f"API key {key_id} does not belong to account {account_number}.")
            self.handle_completed_failure(error)
            return
        llmclient_api_key, created = LLMClientAPIKey.objects.get_or_create(llmclient=llmclient, api_key=api_key)
        LLMClientAPIKey.attachments_changed(llmclient)
        msg = f"API key {key_id} '{llmclient_api_key.api_key.description}'"
        if created:
            self.handle_completed_success(msg + f" has been added to llmclient {name}")
        else:
            self.handle_completed_success(msg + f" is already associated with llmclient {name}")
