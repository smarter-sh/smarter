"""
The Pydantic model of a whole LLMHostCompute manifest.

It validates a manifest when it is applied, and its JSON Schema is part of the Smarter api contract. Its sections are in
modules of their own, beside this one: ``metadata``, ``spec`` (the node, its node group and its price) and ``status``.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMLLMHostComputeMetadata
from .spec import SAMLLMHostComputeSpec
from .status import SAMLLMHostComputeStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of the manifest in error messages: ``LLMHostCompute``."""


class SAMLLMHostCompute(AbstractSAMBase):
    """The manifest of an LLMHostCompute: a type of Kubernetes node on which LLMHosts run."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMLLMHostComputeMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMLLMHostComputeSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMLLMHostComputeStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
