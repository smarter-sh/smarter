"""The ``deploy_llmclient`` command, which deploys an LLMClient on its default host."""

from typing import Optional

from smarter.apps.core.account.models import Account
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Mark an LLMClient as deployed, which queues its deployment.

    The LLMClient is identified by its name and its account, and the account by its number or its company name. Celery
    tasks then deploy it at ``<llmclient>.<account number>.<api domain>``
    (:mod:`smarter.apps.frontoffice.llmclient.tasks.deploy_default_api`), so the command ends before the LLMClient can
    be reached there. An LLMClient that is already deployed is not deployed again.

    .. code-block:: console

        python manage.py deploy_llmclient --account_number 3141-5926-5359 --name example
    """

    def add_arguments(self, parser):
        """
        Add the ``--account_number``, ``--company_name`` and ``--name`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, help="The Smarter account number to which the user belongs")
        parser.add_argument("--company_name", type=str, help="The company name to which the user belongs")
        parser.add_argument("--name", type=str, help="The name/subdomain for the new LLMClient")

    def handle(self, *args, **options):
        """
        Set ``LLMClient.deployed`` and save the LLMClient, which queues the deployment.

        If both an account number and a company name are given, the account number is used.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options: ``account_number``, ``company_name`` and ``name``.
        :raises SmarterValueError: If neither an account number nor a company name is given.
        :raises SystemExit: With status 1, if there is no such account or LLMClient.
        """

        # FIX NOTE: this needs to be implemented by username rather than account number or company name.
        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]
        name = options["name"]

        account: Optional[Account] = None
        llmclient: Optional[LLMClient] = None

        if options["account_number"]:
            try:
                account = Account.objects.get(account_number=account_number)
            except Account.DoesNotExist as e:
                self.handle_completed_failure(e, msg=f"Account {account_number} not found.")
                return
        elif options["company_name"]:
            try:
                account = Account.objects.get(company_name=company_name)
            except Account.DoesNotExist as e:
                self.handle_completed_failure(e, msg=f"Account {company_name} not found.")
                return
        else:
            self.handle_completed_failure(msg="You must provide either an account number or a company name.")
            raise SmarterValueError("You must provide either an account number or a company name.")

        try:
            llmclient = LLMClient.objects.get(user_profile__account=account, name=name)
        except LLMClient.DoesNotExist as e:
            self.handle_completed_failure(
                e, msg=f"LLMClient {name} not found for account {account.account_number} {account.company_name}."
            )
            return

        llmclient.deployed = True
        llmclient.save()
        self.handle_completed_success()
