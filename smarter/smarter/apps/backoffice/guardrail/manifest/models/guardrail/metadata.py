"""The ``metadata`` section of a Guardrail manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# Guardrail
from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMGuardrailMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of a Guardrail.

    An LLMClient or Proxy lists the guardrail by ``name`` in its
    ``spec.guardrails``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
