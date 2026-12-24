"""Smarter API Manifest - Orchestrator.metadata."""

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
    """Smarter API Orchestrator Manifest - Metadata class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
