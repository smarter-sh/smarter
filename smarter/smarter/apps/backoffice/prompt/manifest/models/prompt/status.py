"""The read-only ``status`` section of a Prompt manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMPromptStatus(AbstractSAMStatusBase):
    """When a chat session was started, and when it last changed."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
