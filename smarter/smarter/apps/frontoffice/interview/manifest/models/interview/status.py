"""Smarter API Manifest - Interview.status."""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    MANIFEST_KIND,
)
from smarter.lib.manifest.models import AbstractSAMStatusBase

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMInterviewStatus(AbstractSAMStatusBase):
    """
    Smarter API Interview Manifest - Status class.

    Read only. The LLMClients that use the Interview are reported in ``dependencies``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"{class_identifier}.account_number: The account owner of this {MANIFEST_KIND}. Read only.",
    )

    username: str = Field(
        description=f"{class_identifier}.username: The Smarter user who created this {MANIFEST_KIND}. Read only.",
    )
