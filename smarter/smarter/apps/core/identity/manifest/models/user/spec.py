"""
The ``spec`` section of a User manifest: who the person is, and where they belong.

The section keeps two things apart. ``config`` describes the person, who is the same everywhere: their name, their email
address, and whether they may sign in. ``accounts`` lists the groups to which they belong, and their role can differ
from one to the next. For example, Ada administers one department, and is an ordinary member of another:

.. code-block:: yaml

    spec:
      config:
        firstName: Ada
        lastName: Example
        email: ada@example.com
        isStaff: false
        isActive: true
      accounts:
        - accountNumber: "1234-5678-9012"
          isAccountAdmin: true
        - accountNumber: "1234-5678-9013"

**What it provides**

- :class:`SAMUserSpecConfig` defines ``config``.
- :class:`SAMUserAccountMembership` defines one entry of ``accounts``.
- :class:`SAMUserSpec` is the section as a whole.

These models check only the form of the values: that an account number is well formed, and that no account is listed
twice. Whether the accounts exist, and who may change the user, is checked when the manifest is applied, by
:mod:`smarter.apps.core.identity.manifest.brokers.user.authority`.
"""

import os
from typing import ClassVar, Optional

from pydantic import Field, field_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.validators import SmarterValidator

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMUserSpecConfig(AbstractSAMSpecBase):
    """
    The ``spec.config`` of a User manifest: the person's name, email address, status and password.

    ``apply`` copies these values onto the user, so a value that the manifest omits is replaced by its default.

    - ``isActive``: whether the user may sign in. The ``deploy`` and ``undeploy`` commands set the same value.
    - ``isStaff``: whether the user has access to the Django admin site, and administers every account to which they
      belong. To give someone authority over one account only, use ``isAccountAdmin`` in ``spec.accounts``.
    - ``passwordSecret``: the name of a Secret whose value becomes the user's password each time the manifest is
      applied. Omit it to leave the password unchanged. ``describe`` always returns null, and never shows which Secret
      was used.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    firstName: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.firstName[str]. Optional. The first name of the {MANIFEST_KIND}."),
    )
    lastName: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.lastName[str]. Optional. The last name of the {MANIFEST_KIND}."),
    )
    email: str = Field(
        ...,
        description=(f"{class_identifier}.email[str]. The email address of the {MANIFEST_KIND}."),
    )
    isStaff: Optional[bool] = Field(
        False,
        description=(
            f"{class_identifier}.isStaff[bool]. Optional. Designates whether the {MANIFEST_KIND} has admin permissions."
        ),
    )
    isActive: bool = Field(
        ...,
        description=(
            f"{class_identifier}.isActive[bool]. Designates whether this {MANIFEST_KIND} should be treated as active."
        ),
    )
    passwordSecret: Optional[str] = Field(
        None,
        description=(
            f"{class_identifier}.passwordSecret[str]. Optional. The name of a Secret whose value becomes the "
            f"{MANIFEST_KIND}'s password, each time the manifest is applied, e.g. the published password of a "
            "demonstration user. A manifest never holds a password itself. Only a superuser may set it."
        ),
    )


class SAMUserAccountMembership(AbstractSAMSpecBase):
    """
    One entry of a User manifest's ``spec.accounts``: the person's membership of one account.

    A person can belong to several accounts, and have a different role in each. For example, an instructor administers
    the accounts of the two class sections that she teaches, and is an ordinary member of the evening course in which
    she is a student. Her manifest then has three entries.

    ``apply`` creates each membership that is missing, and updates the others. Removing an entry from the manifest does
    not end the membership, because that would delete every resource that the person owns in the account. An account may
    be listed only once.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".accounts"

    accountNumber: str = Field(
        ...,
        description=(
            f"{class_identifier}.accountNumber[str]. The number of an account that the {MANIFEST_KIND} belongs to."
        ),
    )
    isAccountAdmin: bool = Field(
        False,
        description=(
            f"{class_identifier}.isAccountAdmin[bool]. Optional. Whether the {MANIFEST_KIND} administers this account, "
            "and only this one: manages every resource in it. Default: false."
        ),
    )

    @field_validator("accountNumber")
    def validate_account_number(cls, v):
        """
        Check that the account number has the form ``1234-5678-9012``.

        :param v: The account number.
        :returns: The account number, unchanged.
        :raises SmarterValueError: If the value is not an account number.
        """
        if not SmarterValidator.is_valid_account_number(v):
            raise SmarterValueError("Invalid account number. Example: '1234-5678-9012'")
        return v


class SAMUserSpec(AbstractSAMSpecBase):
    """
    The ``spec`` of a User manifest: who the person is, and to which accounts they belong.

    ``config`` is required, and describes the person. ``accounts`` is optional: without it, the user becomes a member of
    the account of whoever applies the manifest.

    ``describe`` includes ``accounts`` only for a superuser, so that the administrators of one account cannot see to
    which others a user belongs.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMUserSpecConfig = Field(
        ...,
        description=(f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."),
    )
    accounts: Optional[list[SAMUserAccountMembership]] = Field(
        None,
        description=(
            f"{class_identifier}.accounts[list]. Optional. The accounts that the {MANIFEST_KIND} belongs to, e.g. the "
            "departments of an organization, each with whether the user administers it. Omitted, the user belongs to "
            "the account of whoever applies the manifest. Apply adds each membership that is missing and updates the "
            "others, but never removes one, which would delete every resource that the user owns in that account. "
            "A superuser may list any account; anyone else only accounts that they administer."
        ),
    )

    @field_validator("accounts")
    def validate_accounts(cls, v):
        """
        Check that no account is listed twice.

        :param v: The memberships, or None.
        :returns: The memberships, unchanged, or None.
        :raises SmarterValueError: If an account is listed more than once.
        """
        if v is None:
            return v
        account_numbers = [membership.accountNumber for membership in v]
        if len(account_numbers) != len(set(account_numbers)):
            raise SmarterValueError("Each account may be listed only once in accounts.")
        return v
