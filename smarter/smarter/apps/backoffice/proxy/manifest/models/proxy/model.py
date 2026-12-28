"""The manifest of a Proxy: its ``metadata``, ``spec`` and ``status`` sections, as one Pydantic model."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMProxyMetadata
from .spec import SAMProxySpec
from .status import SAMProxyStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this section in the models' error messages."""


class SAMProxy(AbstractSAMBase):
    """The manifest of a Proxy: a governed route from an application to an LLM provider's API."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMProxyMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMProxySpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMProxyStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
