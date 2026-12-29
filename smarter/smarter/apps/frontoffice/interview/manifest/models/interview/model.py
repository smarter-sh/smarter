"""The manifest of an Interview."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMInterviewMetadata
from .spec import SAMInterviewSpec
from .status import SAMInterviewStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The prefix of the manifest's field descriptions: ``Interview``."""


class SAMInterview(AbstractSAMBase):
    """The manifest of an Interview: a structured conversation, such as a form, a quiz, an order or a poll."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMInterviewMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMInterviewSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMInterviewStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
