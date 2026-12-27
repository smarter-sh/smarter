"""
The ``metadata`` section of an Account manifest: the account's name, and its number.

An account has two identifiers, for two purposes. People use its name, for example in ``smarter describe account
biology_101``. Other manifests use its number, for example the manifest of a student who belongs to the account. Every
kind has a name. The number is particular to accounts, so :class:`SAMAccountMetadata` adds the field ``accountNumber``
to the fields that all kinds share.

The number is optional. An organization with several platforms, such as one for testing and one for production, sets it,
so that the same User manifests work on both. :mod:`smarter.apps.core.identity.manifest.brokers.account.authority`
enforces its rules when the manifest is applied.
"""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMAccountMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of an Account manifest: the account's name and, optionally, its number.

    ``name`` identifies the account to every command, such as ``smarter describe account acme``. Other manifests refer
    to the account by its number instead, for example in a User's ``spec.accounts``.

    Set ``accountNumber`` when an organization applies the same manifests to several platforms, so that its accounts
    have the same numbers on each of them. The number takes effect only when the manifest creates the account. If it
    differs from the number of the existing account, or belongs to another account, the manifest is refused.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: Optional[str] = Field(
        None,
        description=(
            f"{class_identifier}.accountNumber[str]. The 12-digit number of the Smarter {MANIFEST_KIND}, in the format "
            "'####-####-####'. Applying a manifest that creates the account gives it this number, so that an "
            "organization's accounts have the same numbers on every platform; omitted, a new account gets a random "
            "one. It never changes: a manifest whose number differs from its existing account's is refused."
        ),
    )
