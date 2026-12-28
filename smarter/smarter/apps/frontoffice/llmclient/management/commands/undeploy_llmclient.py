"""The ``undeploy_llmclient`` command, which removes an LLMClient from its default host."""

from typing import Optional

from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tasks.queue import queue_undeploy_default_api
from smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api import (
    undeploy_default_api,
)
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Mark an LLMClient as not deployed, and delete the DNS record of its default host.

    The LLMClient is identified by its name and its account, and the account by its number or its company name. The
    :func:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api.undeploy_default_api` task deletes the A
    record. It is queued, or runs in the command's own process with ``--foreground``. The LLMClient itself remains, and
    can be deployed again with ``manage.py deploy_llmclient``.

    .. code-block:: console

        python manage.py undeploy_llmclient --account_number 3141-5926-5359 --name example
    """

    def add_arguments(self, parser):
        """
        Add the ``--account_number``, ``--company_name``, ``--name`` and ``--foreground`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, help="The Smarter account number to which the user belongs")
        parser.add_argument("--company_name", type=str, help="The company name to which the user belongs")
        parser.add_argument("--name", type=str, help="The name/subdomain of the LLMClient")
        parser.add_argument("--foreground", action="store_true", help="Run the task in the foreground")

    def _get_account(self, account_number: Optional[str], company_name: Optional[str]) -> Optional[Account]:
        """
        Return the account that the options identify, and report the failure if there is none.

        :param account_number: The ``--account_number`` option, which takes precedence, or None.
        :param company_name: The ``--company_name`` option, or None.
        :returns: The account.
        :raises SystemExit: With status 1, if neither option is given, or there is no such account.
        """
        if account_number:
            try:
                account = Account.objects.get(account_number=account_number)
            except Account.DoesNotExist as e:
                self.handle_completed_failure(e, msg=f"Account {account_number} not found.")
                return None
        elif company_name:
            try:
                account = Account.objects.get(company_name=company_name)
            except Account.DoesNotExist as e:
                self.handle_completed_failure(e, msg=f"Account {company_name} not found.")
                return None
        else:
            error = CommandError("You must provide either an account number or a company name.")
            self.handle_completed_failure(error)
            return None
        return account

    def handle(self, *args, **options):
        """
        Save the LLMClient as not deployed, and queue or run the task that deletes its A record.

        An LLMClient that is neither deployed nor has a DNS verification status to reset is reported as a failure, and
        is not changed.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options: ``account_number``, ``company_name``, ``name`` and ``foreground``.
        :raises SystemExit: With status 1, if there is no such account or LLMClient, or it is not deployed.
        """

        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]
        name = options["name"]
        foreground = options["foreground"]

        account = self._get_account(account_number, company_name)
        if account is None:
            return

        try:
            llmclient = LLMClient.objects.get(user_profile__account=account, name=name)
        except LLMClient.DoesNotExist as e:
            self.handle_completed_failure(
                e, msg=f"LLMClient {name} not found for account {account.account_number} {account.company_name}."
            )
            return

        if (
            not llmclient.deployed
            and llmclient.dns_verification_status == llmclient.DnsVerificationStatusChoices.NOT_VERIFIED
        ):
            error = CommandError(f"{llmclient.hostname} is not currently deployed.")
            self.handle_completed_failure(error)
            return

        # undeploy_default_api does nothing to an llmclient that is deployed, which it takes to have
        # been deployed again since it was queued. asynchronous: no signal, which would queue it twice.
        llmclient.deployed = False
        llmclient.save(asynchronous=True)
        if foreground:
            self.stdout.write(self.style.NOTICE(f"Undeploying {llmclient.hostname}"))
            undeploy_default_api(llmclient_id=llmclient.id)
        else:
            self.stdout.write(self.style.NOTICE(f"Undeploying {llmclient.hostname} as a Celery task."))
            queue_undeploy_default_api(llmclient)

        self.handle_completed_success()
