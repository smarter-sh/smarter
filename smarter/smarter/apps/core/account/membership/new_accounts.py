"""
Creating accounts: one path for the command line and the web console, and the checks that both apply.

An account can be created with ``manage.py create_account``, or on the web console's Add New Account page
(:mod:`smarter.apps.core.account.api.web.new_accounts`), which runs the same command with :func:`run_create_account`.

**What it provides**

- **The checks**: :func:`check_account_is_new` finds out whether the company name or the account number is taken, and
  :func:`check_account_details` validates the optional fields. The console's page calls them before it creates anything,
  and the command calls them again.
- **The details**: :class:`AccountDetails` holds the optional fields, so that the command's options, the console's form
  and the :class:`~smarter.apps.core.account.models.Account` model use the same names.
- **The name**: :func:`account_resource_name` derives the account's snake case name from its company name.
- **The command**: :func:`run_create_account` creates the account, and never changes one that exists.

.. code-block:: python

    check_account_is_new("Acme Corp", "")
    check_account_details(AccountDetails(country="US", timezone="America/New_York"))
    account_resource_name("CS 4410, Fall (Section 1)")  # 'cs_4410_fall_section_1'
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, fields
from io import StringIO
from typing import Literal, Optional

from django.core.management import call_command

from smarter.apps.core.account.models import Account
from smarter.apps.core.account.validators import ACCOUNT_CODE_VALIDATORS
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import to_snake_case

SHARE_WITH_SELF = "self"
"""The ``share_scope`` value with which a new account shares its resources with itself and the accounts under it."""


@dataclass
class AccountDetails:
    """
    The optional fields of an account: its address, phone number and codes, each named as the model's field.

    The ``create_account`` command builds one from its options, and the web console's account pages from their forms.
    :func:`check_account_details` then validates it, and :meth:`given` returns the values to save.

    **Fields**

    - None means that no value was given, so the account's field is left as it is.
    - ``country`` is an ISO 3166 code, ``language`` a BCP 47 tag, ``timezone`` an IANA time zone and ``currency`` an ISO
      4217 code. They follow the rules of the Account manifest (:mod:`smarter.apps.core.account.validators`).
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

        :returns: The values, by field name.
        """
        values = asdict(self)
        return {name: value for name, value in values.items() if value is not None}


ACCOUNT_DETAIL_FIELDS = tuple(field.name for field in fields(AccountDetails))
"""The names of the fields of :class:`AccountDetails`, in their order."""


class AccountDetailError(Exception):
    """
    A value that one of an account's fields can't hold.

    :func:`check_account_details` raises it for the first invalid field. The ``create_account`` command reports it as a
    ``CommandError``, and the web console shows its own translated message beside the field, which it chooses from
    ``field`` and ``reason``.

    :param field: The field's name.
    :param reason: ``too_long`` if the value exceeds the column's length, or ``invalid`` for a code that doesn't exist.
    """

    def __init__(self, field: str, reason: Literal["too_long", "invalid"]):
        self.field = field
        self.reason = reason
        super().__init__(f"{field} is {'too long' if reason == 'too_long' else 'not valid'}.")


def check_account_details(details: AccountDetails) -> None:
    """
    Check that an account's optional fields are valid.

    :param details: The fields.
    :raises AccountDetailError: For the first field whose value is too long, or isn't a valid code.
    """
    for name, value in details.given().items():
        max_length = Account._meta.get_field(name).max_length  # type: ignore[union-attr]
        if max_length and len(value) > max_length:
            raise AccountDetailError(name, "too_long")
        validator = ACCOUNT_CODE_VALIDATORS.get(name)
        if validator is None:
            continue
        try:
            validator(value)
        except SmarterValueError as e:
            raise AccountDetailError(name, "invalid") from e


class AccountConflictError(Exception):
    """
    The company name or the account number of an account already belongs to another account.

    :func:`check_account_is_new` raises it before an account is created, and :func:`check_company_name_is_free` also
    when one is renamed. The caller doesn't save: the ``create_account`` command fails with a ``CommandError``, and the
    web console reports the conflict. Company names are compared without regard to case.

    :param field: The value that is taken: ``company_name`` or ``account_number``.
    """

    def __init__(self, field: Literal["company_name", "account_number"]):
        self.field = field
        label = "company name" if field == "company_name" else "account number"
        super().__init__(f"The {label} belongs to another account.")


def check_company_name_is_free(company_name: str, account: Optional[Account] = None) -> None:
    """
    Check that no other account has a company name, regardless of case.

    :param company_name: The company name.
    :param account: The existing account that is to have the name, or None for a new account.
    :raises AccountConflictError: If another account has it.
    """
    others = Account.objects.filter(company_name__iexact=company_name)
    if account is not None:
        others = others.exclude(pk=account.pk)
    if others.exists():
        raise AccountConflictError("company_name")


def check_account_is_new(company_name: str, account_number: str) -> None:
    """
    Check that no account has a company name, regardless of case, or an account number.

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
    Run ``manage.py create_account`` for an API, without changing an account that exists.

    The command's output is discarded.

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
