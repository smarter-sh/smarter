"""The read-only ``status`` section of a connection manifest."""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMConnectionCommonStatus(AbstractSAMStatusBase):
    """The owner of a connection, as ``smarter describe`` reports it."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    account_number: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
