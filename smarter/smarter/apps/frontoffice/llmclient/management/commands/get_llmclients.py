"""The ``get_llmclients`` command, which lists the hosts of an account's LLMClients."""

from typing import Optional

from smarter.apps.core.account.models import Account
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Print the host of each LLMClient of an account, one per line.

    The host is the one at which the LLMClient is currently served: its custom host or default host if it is deployed,
    and otherwise the platform's own domain. The account is identified by its number or its company name.

    .. code-block:: console

        python manage.py get_llmclients --account_number 3141-5926-5359
    """

    def add_arguments(self, parser):
        """
        Add the ``--account_number`` and ``--company_name`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, help="The Smarter account number to which the user belongs")
        parser.add_argument("--company_name", type=str, help="The company name to which the user belongs")

    def handle(self, *args, **options):
        """
        Print the hosts of the account's LLMClients.

        If both an account number and a company name are given, the account number is used. If there is no such account,
        the command fails.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options: ``account_number`` and ``company_name``.
        :raises SystemExit: With status 1, if there is no such account.
        :raises SmarterValueError: If neither an account number nor a company name is given.
        """

        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]

        account: Optional[Account] = None

        if options["account_number"]:
            try:
                account = Account.get_cached_object(account_number=account_number)
            except Account.DoesNotExist as e:
                self.handle_completed_failure(e, msg=f"Account {account_number} not found.")
                return
        elif options["company_name"]:
            try:
                account = Account.get_cached_object(company_name=company_name)
            except Account.DoesNotExist as e:
                self.handle_completed_failure(e, msg=f"Account {company_name} not found.")
                return
        else:
            raise SmarterValueError("You must provide either an account number or a company name.")

        llmclients = LLMClient.objects.filter(user_profile__account=account)

        for llmclient in llmclients:
            print(f"{llmclient.hostname}")

        self.handle_completed_success()
