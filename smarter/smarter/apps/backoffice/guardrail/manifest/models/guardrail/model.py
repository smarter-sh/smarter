"""
The Pydantic model of a whole Guardrail manifest.

:class:`SAMGuardrail` validates a manifest when it is applied, and its JSON Schema is part of the Smarter api contract.
Its sections are in modules of their own, beside this one: ``metadata``, ``spec`` and ``status``.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMGuardrailMetadata
from .spec import SAMGuardrailSpec
from .status import SAMGuardrailStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of the manifest in error messages: ``Guardrail``."""


class SAMGuardrail(AbstractSAMBase):
    """The manifest of a Guardrail: a rule that inspects the text between people, an LLM and its tools."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMGuardrailMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMGuardrailSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMGuardrailStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
