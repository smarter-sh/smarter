"""
The Pydantic model of an Orchestrator manifest, which joins its metadata, spec and status.

The broker (:class:`~smarter.apps.backoffice.orchestrator.manifest.brokers.orchestrator.SAMOrchestratorBroker`) loads a
manifest into it, which validates the manifest, and builds one from the database for ``smarter describe``.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMOrchestratorMetadata
from .spec import SAMOrchestratorSpec
from .status import SAMOrchestratorStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of the manifest in validation errors: ``Orchestrator``."""


class SAMOrchestrator(AbstractSAMBase):
    """The manifest of an Orchestrator: several LLMClients that work together on one objective."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMOrchestratorMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMOrchestratorSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMOrchestratorStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
