"""The manifest of a plugin."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import (
    SAMPluginCommonMetadata,
)
from .spec import (
    SAMPluginCommonSpec,
)
from .status import (
    SAMPluginCommonStatus,
)

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMPluginCommon(AbstractSAMBase):
    """The fields that the manifests of every kind of plugin have in common."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMPluginCommonMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )

    spec: SAMPluginCommonSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )

    status: Optional[SAMPluginCommonStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
