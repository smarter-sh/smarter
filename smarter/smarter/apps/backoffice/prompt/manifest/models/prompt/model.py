"""The manifest of a Prompt: its ``metadata``, ``spec`` and ``status`` sections, as one Pydantic model."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMPromptMetadata
from .spec import SAMPromptSpecConfig
from .status import SAMPromptStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this section in the models' error messages."""


class SAMPrompt(AbstractSAMBase):
    """The manifest of a Prompt: one chat session with an LLMClient."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMPromptMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMPromptSpecConfig = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMPromptStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
