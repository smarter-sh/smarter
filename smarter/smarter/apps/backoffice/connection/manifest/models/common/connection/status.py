"""
The Pydantic model of the ``status`` section in the manifest of a connection of either kind.

The section reports facts that only the platform knows, such as the owner. The ``describe`` command returns it, and
``apply`` ignores it.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The name of this module, ``status``."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""
The ``class_identifier`` of the section, ``Connection.status``.

SAM models use it to name themselves in error messages.
"""


class SAMConnectionCommonStatus(AbstractSAMStatusBase):
    """The owner of a connection, as ``smarter describe`` reports it."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    account_number: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
