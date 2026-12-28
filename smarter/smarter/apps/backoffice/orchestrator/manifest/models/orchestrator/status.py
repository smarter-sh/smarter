"""
The ``status`` section of an Orchestrator manifest, which Smarter writes and a manifest cannot set.

``smarter describe`` reports it, and it is ignored when a manifest is applied.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in validation errors: ``Orchestrator.status``."""


class SAMOrchestratorStatus(AbstractSAMStatusBase):
    """The owner of an Orchestrator, as ``smarter describe`` reports it."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
