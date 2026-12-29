"""The ``metadata`` section of an Interview manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The prefix of the section's field descriptions: ``Interview.metadata``."""


class SAMInterviewMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of an Interview.

    An LLMClient refers to the interview by its ``name``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
