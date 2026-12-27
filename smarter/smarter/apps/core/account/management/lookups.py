"""
Lookups: how the account app's management commands find the account or user that an operator names on the command line.

An operator identifies an account by its number or its company name, and a user by a username or an email address. Each
function of this module finds the one row that matches the command's options. If no row matches, or more than one does,
it raises a :class:`~django.core.management.base.CommandError` whose message tells the operator what to do. Django
prints a ``CommandError`` as a single line, without a stack trace, and exits with status 1.

For example, ``manage.py add_account_contact --company_name "Example Inc" --username jdoe`` calls
``get_account(company_name="Example Inc")`` and ``get_user("jdoe")``. If two accounts are named Example Inc,
:func:`get_account` tells the operator to use ``--account_number`` instead.
"""

from typing import Optional

from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account, User, UserProfile


def get_account(account_number: Optional[str] = None, company_name: Optional[str] = None) -> Account:
    """
    Return the account with an account number, or otherwise with a company name.

    :param account_number: The account number, such as ``3141-5926-5359``. If it is given, ``company_name`` is ignored.
    :param company_name: The account's company name.
    :returns: The account.
    :raises CommandError: If neither is given, or if no account, or more than one, matches.
    """
    if account_number:
        lookup, description = {"account_number": account_number}, f"account number {account_number}"
    elif company_name:
        lookup, description = {"company_name": company_name}, f"company name {company_name}"
    else:
        raise CommandError("Provide an --account_number or a --company_name.")
    try:
        return Account.objects.get(**lookup)
    except Account.DoesNotExist as e:
        raise CommandError(f"There is no account with the {description}.") from e
    except Account.MultipleObjectsReturned as e:
        raise CommandError(f"Several accounts have the {description}. Use --account_number instead.") from e


def get_user(username: str) -> User:
    """
    Return the user with a username.

    :param username: The username.
    :returns: The user.
    :raises CommandError: If the user does not exist.
    """
    try:
        return User.objects.get(username=username)
    except User.DoesNotExist as e:
        raise CommandError(f"There is no user with the username {username}.") from e


def get_user_profile(description: str, account: Optional[Account] = None, **lookup) -> UserProfile:
    """
    Return the user profile that matches a query.

    :param description: How the operator identified the user, for the error message, such as ``username jdoe``.
    :param account: The account to search, or None for all accounts.
    :param lookup: The query on :class:`~smarter.apps.core.account.models.UserProfile`, such as
        ``user__email="jdoe@example.com"``.
    :returns: The user profile.
    :raises CommandError: If no user profile, or more than one, matches.
    """
    if account is not None:
        lookup["account"] = account
    try:
        return UserProfile.objects.get(**lookup)
    except UserProfile.DoesNotExist as e:
        where = f" in account {account.account_number}" if account is not None else ""
        raise CommandError(f"There is no user with the {description}{where}.") from e
    except UserProfile.MultipleObjectsReturned as e:
        raise CommandError(
            f"The user with the {description} belongs to several accounts. "
            "Add --account_number or --company_name to choose one."
        ) from e
