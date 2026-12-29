"""The read-only ``status`` section of an Interview manifest."""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The prefix of the section's field descriptions: ``Interview.status``."""


class SAMInterviewStatus(AbstractSAMStatusBase):
    """
    The owner of an Interview, as ``smarter describe`` reports it.

    Read only. The LLMClients that use the Interview are reported in ``dependencies``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
