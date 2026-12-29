"""The read-only ``status`` section of a Prompt manifest, which has only the fields that every kind has."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMPromptStatus(AbstractSAMStatusBase):
    """When a chat session was started, and when it last changed."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
