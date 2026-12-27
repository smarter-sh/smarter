"""
The ``add_account_contact`` command: adds an email address to an account's contacts.

An account's contacts are the people whom Smarter notifies about the account. A new contact automatically receives the
welcome email, unless the address has unsubscribed. The command doesn't create a user, and changes nothing if the
account already has a contact with the address.

**Command line**

::

    python manage.py add_account_contact (--account_number=<number> | --company_name=<name>)
        (--email=<email> | --username=<username>) [--language=<code>]

- ``--account_number``: the number of the account.
- ``--company_name``: the company name of the account, if ``--account_number`` is omitted.
- ``--email``: the email address of the contact.
- ``--username``: the username of an existing user, whose email address is used instead of ``--email``.
- ``--language``: the language of the welcome email, one of the codes of ``settings.LANGUAGES``, such as ``es``. The
  default is the preferred language of the user with the address (``UserProfile.language``), or English for a contact
  who isn't a user.

The command fails if the account or the user does not exist, or if no email address is given.
"""

from django.core.management.base import CommandError

from smarter.apps.core.account.management.lookups import get_account, get_user
from smarter.apps.core.account.models import AccountContact, welcome_email_languages
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py add_account_contact``, which adds a contact to an account.

    An operator runs it to add somebody who has no Smarter user, or whose contact was deleted. :meth:`handle` finds the
    account and the email address, and saves an :class:`~smarter.apps.core.account.models.AccountContact`. Saving it for
    the first time sends the welcome email, so running the command again for the same address sends nothing.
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
        parser.add_argument(
            "--language",
            type=str,
            choices=welcome_email_languages(),
            help="The language of the welcome email that a new contact is sent. Default: the user's preferred language, or English",
        )

    def handle(self, *args, **options):
        """
        Add the contact to the account, which sends the welcome email to a new contact.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If the account or the user does not exist, or no email address is given.
        """
        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]
        username = options["username"]
        email = options["email"]
        language = options.get("language")

        account = get_account(account_number=account_number, company_name=company_name)
        if username:
            email = get_user(username).email
        if not email:
            raise CommandError("Provide an --email, or the --username of a user.")

        # a new contact is sent the welcome email, in the given language, when it is saved.
        account_contact = AccountContact.objects.filter(account=account, email=email).first()
        if not account_contact:
            AccountContact(account=account, email=email).save(language=language)
            self.handle_completed_success(
                msg=f"Account Contact {email} added to account {account.account_number} {account.company_name}."
            )

        else:
            self.handle_completed_success(
                msg=f"Account Contact {email} already exists for account {account_contact.account.account_number} {account_contact.account.company_name}."
            )
        return
