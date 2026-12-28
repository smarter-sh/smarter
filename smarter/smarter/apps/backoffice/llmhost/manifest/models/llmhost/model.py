"""
The Pydantic model of a whole LLMHost manifest.

It validates a manifest when it is applied, and its JSON Schema is part of the Smarter api contract. Its sections are in
modules of their own, beside this one: ``metadata``, ``spec`` (the model, the server that runs it, and the resources
that it needs) and ``status``.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMLLMHostMetadata
from .spec import SAMLLMHostSpec
from .status import SAMLLMHostStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of the manifest in error messages: ``LLMHost``."""


class SAMLLMHost(AbstractSAMBase):
    """The manifest of an LLMHost: a model that Smarter runs on the platform's own Kubernetes cluster."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMLLMHostMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMLLMHostSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMLLMHostStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
