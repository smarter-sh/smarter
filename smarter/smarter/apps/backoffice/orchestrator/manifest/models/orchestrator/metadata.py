"""The ``metadata`` section of an Orchestrator manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# Orchestrator
from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMOrchestratorMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of an Orchestrator: the name and description of a team of LLMClients."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
