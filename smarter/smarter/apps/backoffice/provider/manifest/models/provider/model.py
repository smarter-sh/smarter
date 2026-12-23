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
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMProviderMetadata
from .spec import SAMProviderSpec
from .status import SAMProviderStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMProvider(AbstractSAMBase):
    """A Provider manifest: its metadata, its spec and its read-only status."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMProviderMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMProviderSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMProviderStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
