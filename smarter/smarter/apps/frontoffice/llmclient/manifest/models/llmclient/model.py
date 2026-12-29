"""The Pydantic model of an entire LLMClient manifest, with which the broker validates and describes an LLMClient."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMLLMClientMetadata
from .spec import SAMLLMClientSpec
from .status import SAMLLMClientStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of the manifest in the models' error messages."""


class SAMLLMClient(AbstractSAMBase):
    """The manifest of an LLMClient: an AI application, made of an LLM, its instructions and its tools."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMLLMClientMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMLLMClientSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMLLMClientStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
