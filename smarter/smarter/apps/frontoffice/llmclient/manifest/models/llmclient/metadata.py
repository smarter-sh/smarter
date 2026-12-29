"""The ``metadata`` section of an LLMClient manifest: its name, description, version, tags and annotations."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# LLMClient
from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMLLMClientMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of an LLMClient.

    Its ``name`` is part of the URL at which the LLMClient is deployed.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
