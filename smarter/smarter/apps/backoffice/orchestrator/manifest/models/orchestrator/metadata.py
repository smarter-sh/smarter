"""
The ``metadata`` section of an Orchestrator manifest: its name, description, version, tags and annotations.

Its fields are those of every manifest: see :class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`.
"""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# Orchestrator
from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in validation errors: ``Orchestrator.metadata``."""


class SAMOrchestratorMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of an Orchestrator: the name and description of a team of LLMClients."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
