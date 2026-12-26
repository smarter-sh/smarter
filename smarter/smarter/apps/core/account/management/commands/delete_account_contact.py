"""
The ``delete_account_contact`` command: removes an email address from an account's contacts.

Smarter notifies an account's contacts about the account. This command stops that for one address. It deletes only the
:class:`~smarter.apps.core.account.models.AccountContact`, and leaves the user with the address, if there is one,
unchanged.

**Command line**

::

    python manage.py delete_account_contact (--account_number=<number> | --company_name=<name>)
        (--email=<email> | --username=<username>)

- ``--account_number``: the number of the account.
- ``--company_name``: the company name of the account, if ``--account_number`` is omitted.
- ``--email``: the email address of the contact.
- ``--username``: the username of an existing user, whose email address is used instead of ``--email``.

The command fails if the account, the user or the contact does not exist, or if no email address is given.
"""

from django.core.management.base import CommandError

from smarter.apps.core.account.management.lookups import get_account, get_user
from smarter.apps.core.account.models import AccountContact
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py delete_account_contact``, which removes a contact from an account.

    It is the counterpart of ``add_account_contact``, and identifies the account and the contact by the same options.
    Unlike that command, it fails if there is nothing to do, so an operator notices a mistyped address.
    """

    def add_arguments(self, parser):
        """
        Define the command's options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, help="The Smarter account number to which the user belongs")
        parser.add_argument("--company_name", type=str, help="The company name to which the user belongs")
        parser.add_argument("--email", type=str, help="The email address for the new superuser")
        parser.add_argument("--username", type=str, help="The username for the new superuser")

    def handle(self, *args, **options):
        """
        Delete the contact from the account.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If the account, the user or the contact does not exist, or no email address is given.
        """
        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]
        username = options["username"]
        email = options["email"]

        account = get_account(account_number=account_number, company_name=company_name)
        if username:
            email = get_user(username).email
        if not email:
            raise CommandError("Provide an --email, or the --username of a user.")

        account_contact = AccountContact.objects.filter(account=account, email=email).first()
        if not account_contact:
            raise CommandError(f"{email} is not a contact of account {account.account_number} {account.company_name}.")

        account_contact.delete()
        self.handle_completed_success(
            msg=f"Account Contact {email} removed from account {account_contact.account.account_number} {account_contact.account.company_name}."
        )
