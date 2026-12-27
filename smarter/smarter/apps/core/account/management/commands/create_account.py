"""
The ``create_account`` command: creates an account, or updates an existing one.

An account is a container for people and the resources that they create. It can stand for a company, a functional area
such as marketing, a section of a course, or any other organizational unit. Operators run this command by hand,
``manage.py initialize_account`` runs it for a new platform, and the web console's Add New Account page runs it with
``--create_only``.

**Command line**

::

    python manage.py create_account --company_name=<name> [--account_number=<number>] [--phone_number=<number>]
        [--address1=<text>] [--address2=<text>] [--city=<name>] [--state=<name>] [--postal_code=<code>]
        [--country=<code>] [--language=<tag>] [--timezone=<name>] [--currency=<code>] [--parent=<number>]
        [--share_scope=self|<number>] [--no_shared_resources] [--inactive] [--has_students] [--create_only]

- ``--account_number``: the number of the account. If it is omitted, the command looks for an account with the company
  name, and generates a number for a new one.
- ``--company_name``: the name of the company, department, course or other unit. It is required, unless
  ``--account_number`` names an existing account.
- ``--phone_number``, ``--address1``, ``--address2``, ``--city``, ``--state``, ``--postal_code``: the account's contact
  details.
- ``--country``, ``--language``, ``--timezone``, ``--currency``: an ISO 3166 country code, a BCP 47 language tag, an
  IANA time zone and an ISO 4217 currency code.
- ``--parent``: the number of the account above this one in its organization, such as the company of a department.
- ``--share_scope``: who may read the account's resources. ``self`` allows the accounts below it. The number of one of
  its ancestors allows every account below that ancestor.
- ``--no_shared_resources``: the account, and every account below it, may not use the resources that accounts outside
  its own subtree share. The Smarter account's resources, such as its Providers, are always shared.
- ``--inactive``: the account is inactive, so its Providers don't answer prompts.
- ``--has_students``: the account is for a course, whose users are students. ``create_user`` emails each of them an API
  key.
- ``--create_only``: fail if an account already has the company name or the account number, instead of updating it.

**How it works**

The command first creates or finds the account, and then sets the options that were given. Options that are omitted
leave the fields of an existing account unchanged. Everything happens in one transaction, so a command that fails
creates nothing.
"""

from django.core.management.base import CommandError
from django.db import transaction

from smarter.apps.core.account.membership.new_accounts import (
    ACCOUNT_DETAIL_FIELDS,
    SHARE_WITH_SELF,
    AccountConflictError,
    AccountDetailError,
    AccountDetails,
    account_resource_name,
    check_account_details,
    check_account_is_new,
)
from smarter.apps.core.account.models import Account
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py create_account``, which creates or updates an account.

    :meth:`handle` creates or finds the account, and :meth:`save_details` then sets its other fields. The account is
    saved before its details, because an account can share its resources with itself, which requires that it has an id.

    By default the command is idempotent, so that ``manage.py initialize_account`` can run it on every deployment. The
    web console passes ``--create_only``, so that a person who enters the name of an existing account doesn't change it.
    """

    def add_arguments(self, parser):
        """
        Define the command's options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--account_number", type=str, help="The account number for the new account")
        parser.add_argument("--company_name", type=str, help="The company name for the new account", required=False)
        for name in ACCOUNT_DETAIL_FIELDS:
            parser.add_argument(f"--{name}", type=str, help=f"The account's {name.replace('_', ' ')}")
        parser.add_argument(
            "--parent", type=str, help="The number of the account above this one, e.g. a department's company"
        )
        parser.add_argument(
            "--share_scope",
            type=str,
            help="Who may read the account's resources: 'self' for the accounts under it, or an ancestor's number",
        )
        parser.add_argument(
            "--no_shared_resources",
            action="store_true",
            default=False,
            help="The account, and those under it, may not use what accounts outside its own subtree share",
        )
        parser.add_argument("--inactive", action="store_true", default=False, help="Make the account inactive")
        parser.add_argument(
            "--has_students",
            action="store_true",
            default=False,
            help="The account is a course's, whose users are students: create_user emails each of them an API key",
        )
        parser.add_argument(
            "--create_only",
            action="store_true",
            default=False,
            help="Never change an existing account: fail when one has the company name or the account number.",
        )

    def check_is_new(self, company_name: str, account_number: str) -> None:
        """
        Check that no account has a company name or an account number, for ``--create_only``.

        :param company_name: The company name.
        :param account_number: The account number, or an empty string.
        :raises CommandError: If an account has either.
        """
        try:
            check_account_is_new(company_name, account_number)
        except AccountConflictError as e:
            raise CommandError(f"Could not create the account. {e}")

    def get_details(self, options: dict) -> AccountDetails:
        """
        Return the account's contact details from the command's options.

        :param options: The parsed command-line options.
        :returns: The details.
        :raises CommandError: If a value is too long, or a code does not exist.
        """
        values = {name: options.get(name) for name in ACCOUNT_DETAIL_FIELDS}
        details = AccountDetails(**values)
        try:
            check_account_details(details)
        except AccountDetailError as e:
            raise CommandError(str(e)) from e
        return details

    def get_related_account(self, account_number: str, option: str) -> Account:
        """
        Return the account that ``--parent`` or ``--share_scope`` identifies.

        :param account_number: The number of the account.
        :param option: The name of the option, for the error message.
        :returns: The account.
        :raises CommandError: If the account does not exist.
        """
        account = Account.objects.filter(account_number=account_number).first()
        if account is None:
            raise CommandError(f"--{option}: no account has the number {account_number}.")
        return account

    def get_flags(self, options: dict) -> dict[str, bool]:
        """
        Return the boolean fields of the account that the command's options set.

        :param options: The parsed command-line options.
        :returns: The values, by field name. A flag that was not given is omitted.
        """
        flags = {}
        if options.get("inactive"):
            flags["is_active"] = False
        if options.get("no_shared_resources"):
            flags["use_shared_resources"] = False
        if options.get("has_students"):
            flags["has_students"] = True
        return flags

    def save_details(self, account: Account, details: AccountDetails, options: dict) -> None:
        """
        Set the fields for which options were given, and save the account if there are any.

        :param account: The account, which must already be saved, because it may share its resources with itself.
        :param details: The account's contact details.
        :param options: The parsed command-line options.
        :raises CommandError: If the parent or the share scope does not exist or is not allowed. See
            :meth:`~smarter.apps.core.account.models.Account.validate_hierarchy`.
        """
        values: dict[str, object] = {**details.given(), **self.get_flags(options)}
        parent = options.get("parent")
        share_scope = options.get("share_scope")
        if parent:
            values["parent"] = self.get_related_account(parent, "parent")
        if share_scope == SHARE_WITH_SELF:
            values["share_scope"] = account
        elif share_scope:
            values["share_scope"] = self.get_related_account(share_scope, "share_scope")
        if not values:
            return
        for name, value in values.items():
            setattr(account, name, value)
        try:
            account.save()
        except SmarterValueError as e:
            raise CommandError(str(e)) from e

    @transaction.atomic
    def handle(self, *args, **options):
        """
        Create or update the account, in one transaction.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If an option is invalid, a required option is missing, or ``--create_only`` was given and
            the account exists.
        """
        self.handle_begin()

        account_number = options["account_number"]
        company_name = options["company_name"]
        details = self.get_details(options)
        if options.get("create_only"):
            self.check_is_new(company_name or "", account_number or "")

        if account_number:
            existing = Account.objects.filter(account_number=account_number).first()
            created = existing is None
            if existing is not None:
                account = existing
            else:
                if not company_name:
                    raise CommandError(f"Provide a --company_name for the new account {account_number}.")
                account = Account(
                    account_number=account_number,
                    name=account_resource_name(company_name),
                    description=f"Account for {company_name}",
                )
            if company_name:
                account.company_name = company_name
            account.save()
        else:
            if not company_name:
                raise CommandError("Provide a --company_name, and optionally an --account_number.")
            account, created = Account.objects.get_or_create(company_name=company_name)
        self.save_details(account, details, options)
        if created:
            Account.get_cached_object(invalidate=True, pk=account.pk)  # prime the cache
            self.handle_completed_success(msg=f"Created account: {account.account_number} {account.company_name}")
        else:
            self.handle_completed_success(
                msg=f"Account already exists: {account.account_number} {account.company_name}"
            )
