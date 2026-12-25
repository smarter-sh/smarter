"""
This module provides a Django management command to create a new Account record.

Classes
========
Command
    Implements logic for the ``manage.py create_account`` command.

Command-line Arguments
=======================
--account_number : str, optional
    The account number for the new account.
--company_name : str, optional
    The company name for the new account.
--phone_number, --address1, --address2, --city, --state, --postal_code : str, optional
    The account's contact details.
--country, --language, --timezone, --currency : str, optional
    An ISO 3166 country code, a BCP 47 language tag, an IANA time zone and an ISO 4217 currency code.
--parent : str, optional
    The number of the account above this one in its organization, e.g. a department's company.
--share_scope : str, optional
    Who may read the account's resources: ``self`` for the accounts under it, or the number of one of its ancestors
    for every account under that one.
--no_shared_resources : bool (flag), optional
    The account, and every account under it, may not use what accounts outside its own subtree share. The Smarter
    account's resources, e.g. its Providers, are always shared.
--inactive : bool (flag), optional
    Create the account inactive: its Providers then answer no prompts.
--has_students : bool (flag), optional
    The account is a course's, whose users are students: ``create_user`` emails each of them an API key.
--create_only : bool (flag), optional
    Never change an existing account: fail when an account has the company name or the account number. The web
    console's Add New Account page uses it.

Functionality
=============
- If ``account_number`` is provided, attempts to find or create an Account with that number and associates the company name.
- If only ``company_name`` is provided, finds or creates the Account based on company name.
- Populates account details like name (in snake_case) and description for newly created accounts.
- Success or failure status is reported to the user.

Usage Example
=============
    python manage.py create_account --account_number=<number> --company_name="<name>"
    python manage.py create_account --company_name="<name>" [--create_only]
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
    """Create a new account."""

    def add_arguments(self, parser):
        """Add arguments to the command."""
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
        Check that no account has the company name or the account number, for ``--create_only``.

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
        Return the account's details among the command's options.

        :param options: The options.
        :returns: The details.
        :raises CommandError: If one is too long, or a code doesn't exist.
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
        Return the account that ``--parent`` or ``--share_scope`` names.

        :param account_number: Its number.
        :param option: The option, for the error.
        :returns: The account.
        :raises CommandError: If there is none.
        """
        account = Account.objects.filter(account_number=account_number).first()
        if account is None:
            raise CommandError(f"--{option}: no account has the number {account_number}.")
        return account

    def get_flags(self, options: dict) -> dict[str, bool]:
        """
        Return the account's yes-or-no fields that the command's options set.

        :param options: The options.
        :returns: The fields' values, by name.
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
        Set the options that were given on an account, and save it if there are any.

        :param account: The account, which has been saved already, so that it may share with itself.
        :param details: Its details.
        :param options: The command's options.
        :raises CommandError: If the parent or the share scope isn't possible: see ``Account.validate_hierarchy()``.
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
        """Create the Account."""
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
