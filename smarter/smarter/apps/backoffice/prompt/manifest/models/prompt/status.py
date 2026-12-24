"""Smarter API Manifest - Prompt.status."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMPromptStatus(AbstractSAMStatusBase):
    """Smarter API Prompt Manifest - Status class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
