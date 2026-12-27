"""
The ``send_welcome_email`` command: sends, or sends again, the welcome email to a user or contact of an account.

Smarter sends the welcome email automatically when an :class:`~smarter.apps.core.account.models.AccountContact` is first
saved. An operator uses this command if somebody didn't receive the email, or needs it in another language. If the
account has no contact with the address yet, the command adds one, which sends the email.

**Command line**

::

    python manage.py send_welcome_email [--username=<username>] [--email=<email>]
        [--account_number=<number> | --company_name=<name>] [--language=<code>]

- ``--username``: the username of a user. Their email address is used if ``--email`` is omitted.
- ``--email``: the email address. Without an account, it must be the address of a user.
- ``--account_number`` or ``--company_name``: the account. It is required for an address that isn't a user's, and for a
  user who belongs to several accounts and is identified by the email address.
- ``--language``: the language of the email, one of the codes of ``settings.LANGUAGES``, such as ``es``. The default is
  the user's preferred language (``UserProfile.language``), or English for a contact who isn't a user.

An address that has unsubscribed isn't sent the email.
"""

from typing import Optional

from django.core.management.base import CommandError

from smarter.apps.core.account.management.lookups import get_account
from smarter.apps.core.account.models import (
    Account,
    AccountContact,
    UserProfile,
    welcome_email_languages,
)
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py send_welcome_email``, which sends the welcome email on demand.

    :meth:`handle` determines the account and the email address from the options, and then either sends the email to the
    existing contact, or saves a new contact, which sends the email itself. The email is therefore sent only once in
    both cases.
    """

    def add_arguments(self, parser):
        """
        Define the command's options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, help="The Smarter account number to which the user belongs")
        parser.add_argument("--company_name", type=str, help="The company name to which the user belongs")
        parser.add_argument("--username", type=str, help="The username")
        parser.add_argument("--email", type=str, help="The email address")
        parser.add_argument(
            "--language",
            type=str,
            choices=welcome_email_languages(),
            help="The language of the welcome email. Default: the user's preferred language, or English",
        )

    def get_user_profile(self, description: str, **lookup) -> UserProfile:
        """
        Return the user profile that matches a query.

        :param description: How the operator identified the user, for the error message, such as ``username jdoe``.
        :param lookup: The query on :class:`~smarter.apps.core.account.models.UserProfile`, such as
            ``user__email="jdoe@example.com"``.
        :returns: The user profile.
        :raises CommandError: If no user profile, or more than one, matches.
        """
        try:
            return UserProfile.objects.get(**lookup)
        except UserProfile.DoesNotExist as e:
            raise CommandError(
                f"There is no user with the {description}. To welcome a contact who isn't a user, "
                "add --account_number or --company_name."
            ) from e
        except UserProfile.MultipleObjectsReturned as e:
            raise CommandError(
                f"The user with the {description} belongs to several accounts. "
                "Add --account_number or --company_name to choose one."
            ) from e

    def handle(self, *args, **options):
        """
        Send the welcome email.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If the options don't identify an account and an email address.
        """
        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]
        username = options["username"]
        email = options["email"]
        language = options.get("language")

        account: Optional[Account] = None

        # the contact's email address: given, or the user's.
        if username:
            user_profile = self.get_user_profile(f"username {username}", user__username=username)
            account = user_profile.cached_account
            email = email or user_profile.user.email
        elif email and not (account_number or company_name):
            user_profile = self.get_user_profile(f"email address {email}", user__email=email)
            account = user_profile.cached_account

        # an account number or company name chooses the account, e.g. for a contact who isn't a user.
        if account_number or company_name:
            account = get_account(account_number=account_number, company_name=company_name)

        if not account or not email:
            raise CommandError(
                "Provide a --username, or an --email, and optionally an --account_number or --company_name."
            )

        # a new contact is sent the welcome email when it is saved, so it is only re-sent to an existing contact.
        account_contact = AccountContact.objects.filter(account=account, email=email).first()
        if account_contact:
            account_contact.send_welcome_email(language=language)
        else:
            AccountContact(account=account, email=email).save(language=language)

        self.handle_completed_success()
