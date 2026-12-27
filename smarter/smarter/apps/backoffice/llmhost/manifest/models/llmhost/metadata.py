"""The ``metadata`` section of an LLMHost manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# LLMHost
from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMLLMHostMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of an LLMHost: the name and description of a self-hosted model."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
