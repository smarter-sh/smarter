"""The ``metadata`` section of a Prompt manifest, which has only the fields that every kind has."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMPromptMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Prompt, which identifies one chat session."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
