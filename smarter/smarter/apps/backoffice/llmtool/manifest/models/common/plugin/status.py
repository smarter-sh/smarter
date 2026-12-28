"""
Provides the Pydantic model of the read-only ``status`` section of a plugin's manifest.

``smarter describe`` reports it. A manifest that is applied needs no status.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``Plugin.status``."""


class SAMPluginCommonStatus(AbstractSAMStatusBase):
    """The owner of a plugin, as ``smarter describe`` reports it."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
