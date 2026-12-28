"""The ``metadata`` section of a Prompt manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMPromptMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Prompt, which identifies one chat session."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
