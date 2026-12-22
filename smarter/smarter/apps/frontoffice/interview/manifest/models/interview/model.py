"""Smarter API Interview Manifest."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    MANIFEST_KIND,
)
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.models import AbstractSAMBase

from .metadata import SAMInterviewMetadata
from .spec import SAMInterviewSpec
from .status import SAMInterviewStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMInterview(AbstractSAMBase):
    """Smarter API Manifest - Interview."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMInterviewMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMInterviewSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMInterviewStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
