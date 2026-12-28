"""
The Pydantic model of a whole Provider manifest: its ``apiVersion``, ``kind``, ``metadata``, ``spec`` and ``status``.

:class:`SAMProvider` validates a Provider manifest's YAML, as the cli api's apply receives it, and is what the
Provider broker (:mod:`smarter.apps.backoffice.provider.manifest.brokers.provider`) reads it into and describes a
Provider with. Its JSON Schema is the one that ``POST /api/v1/cli/json-schema/Provider/`` returns, and that the api
contract publishes as ``sam/Provider.schema.json``.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMProviderMetadata
from .spec import SAMProviderSpec
from .status import SAMProviderStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this module's model in its errors: ``Provider``."""


class SAMProvider(AbstractSAMBase):
    """The manifest of a Provider: the API of an LLM vendor, such as OpenAI or Anthropic, and the API key for it."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMProviderMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMProviderSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMProviderStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
