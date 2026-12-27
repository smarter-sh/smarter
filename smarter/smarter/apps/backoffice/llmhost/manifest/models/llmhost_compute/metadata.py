"""The ``metadata`` section of an LLMHostCompute manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMLLMHostComputeMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of an LLMHostCompute.

    An LLMHost names the compute in its ``spec.compute``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
