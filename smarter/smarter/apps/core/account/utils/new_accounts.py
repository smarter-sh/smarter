"""
Creating accounts, with the ``create_account`` management command.

``manage.py create_account`` and the web console's Add New Account page (:mod:`smarter.apps.core.account.api.web.new_accounts`)
both create an account with the one command: the page's api calls it with :func:`run_create_account`.
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, fields
from io import StringIO
from typing import Literal, Optional

from django.core.management import call_command

from smarter.apps.core.account.manifest.models.account.spec import SAMAccountSpecConfig
from smarter.apps.core.account.models import Account
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import to_snake_case

SHARE_WITH_SELF = "self"
"""The ``--share_scope`` of an account that shares its resources with the accounts under it."""


@dataclass
class AccountDetails:
    """
    An account's optional fields, each named as the model's.

    None leaves a field as it is.

    ``country``, ``language``, ``timezone`` and ``currency`` follow the rules of the Account manifest.
    """

    phone_number: Optional[str] = None
    address1: Optional[str] = None
    address2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    postal_code: Optional[str] = None
    country: Optional[str] = None
    language: Optional[str] = None
    timezone: Optional[str] = None
    currency: Optional[str] = None

    def given(self) -> dict[str, str]:
        """
        Return the fields that have a value.

        :returns: The values, by field.
        """
        values = asdict(self)
        return {name: value for name, value in values.items() if value is not None}


ACCOUNT_DETAIL_FIELDS = tuple(field.name for field in fields(AccountDetails))
"""The names of :class:`AccountDetails`' fields."""

CODE_FIELDS = ("country", "language", "timezone", "currency")
"""The fields that are codes, which the Account manifest checks, e.g. with ``validate_country()``."""


class AccountDetailError(Exception):
    """
    A value that an account's field can't have.

    :param field: The field's name.
    :param reason: ``too_long``, or ``invalid`` for a code that doesn't exist.
    """

    def __init__(self, field: str, reason: Literal["too_long", "invalid"]):
        self.field = field
        self.reason = reason
        super().__init__(f"{field} is {'too long' if reason == 'too_long' else 'not valid'}.")


def check_account_details(details: AccountDetails) -> None:
    """
    Check that an account may have these details.

    :param details: The details.
    :raises AccountDetailError: For the first one that it can't.
    """
    for name, value in details.given().items():
        max_length = Account._meta.get_field(name).max_length  # type: ignore[union-attr]
        if max_length and len(value) > max_length:
            raise AccountDetailError(name, "too_long")
        if name not in CODE_FIELDS:
            continue
        validator = getattr(SAMAccountSpecConfig, f"validate_{name}")
        try:
            validator(value)
        except SmarterValueError as e:
            raise AccountDetailError(name, "invalid") from e


class AccountConflictError(Exception):
    """
    The company name or the account number of a new account is another account's.

    :param field: The one that is taken.
    """

    def __init__(self, field: Literal["company_name", "account_number"]):
        self.field = field
        label = "company name" if field == "company_name" else "account number"
        super().__init__(f"The {label} belongs to another account.")


def check_company_name_is_free(company_name: str, account: Optional[Account] = None) -> None:
    """
    Check that no other account has this company name, in any case.

    :param company_name: The company name.
    :param account: The account that is to have it, or None for a new one.
    :raises AccountConflictError: If another account has it.
    """
    others = Account.objects.filter(company_name__iexact=company_name)
    if account is not None:
        others = others.exclude(pk=account.pk)
    if others.exists():
        raise AccountConflictError("company_name")


def check_account_is_new(company_name: str, account_number: str) -> None:
    """
    Check that no account has this company name, in any case, or this account number.

    :param company_name: The company name.
    :param account_number: The account number, or an empty string for an account that has none yet.
    :raises AccountConflictError: If an account has either.
    """
    if account_number and Account.objects.filter(account_number=account_number).exists():
        raise AccountConflictError("account_number")
    check_company_name_is_free(company_name)


def account_resource_name(company_name: str) -> str:
    """
    Return the name of an account's resource, in snake case, from its company name.

    :param company_name: The company name, e.g. ``CS 4410, Fall (Section 1)``.
    :returns: Only lower-case letters, digits and underscores, e.g. ``cs_4410_fall_section_1``, or ``account`` for
        a name that has no such letters.
    """
    snake_case = to_snake_case(company_name)
    decomposed = unicodedata.normalize("NFKD", snake_case)
    plain = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    name = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")
    return name or "account"


# pylint: disable=too-many-arguments
def run_create_account(
    *,
    company_name: str,
    account_number: str,
    details: AccountDetails,
    parent: Optional[str] = None,
    share_scope: Optional[str] = None,
    is_active: bool = True,
    use_shared_resources: bool = True,
) -> None:
    """
    Run ``manage.py create_account`` for an api, without changing an account that exists.

    :param company_name: The company name.
    :param account_number: The account number.
    :param details: Its optional fields.
    :param parent: The number of the account above it, or None for directly under the Smarter account.
    :param share_scope: The number of the account whose whole subtree may read its resources,
        :data:`SHARE_WITH_SELF`, or None to share nothing.
    :param is_active: Whether it is active.
    :param use_shared_resources: Whether it may use what accounts outside its own subtree share.
    :raises CommandError: If the account can't be created, or exists.
    """
    output = StringIO()
    call_command(
        "create_account",
        company_name=company_name,
        account_number=account_number,
        create_only=True,
        parent=parent,
        share_scope=share_scope,
        inactive=not is_active,
        no_shared_resources=not use_shared_resources,
        **details.given(),
        stdout=output,
        stderr=output,
    )


__all__ = [
    "ACCOUNT_DETAIL_FIELDS",
    "SHARE_WITH_SELF",
    "AccountConflictError",
    "AccountDetailError",
    "AccountDetails",
    "account_resource_name",
    "check_account_details",
    "check_account_is_new",
    "check_company_name_is_free",
    "run_create_account",
]
