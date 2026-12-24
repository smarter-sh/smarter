"""Smarter API Manifest - Account.status."""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMAccountStatus(AbstractSAMStatusBase):
    """Smarter API Account Manifest - Status class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    adminAccount: str = Field(
        description=f"{class_identifier}.adminAccount: The designated Smarter admin user for this {MANIFEST_KIND}. Read only.",
    )
