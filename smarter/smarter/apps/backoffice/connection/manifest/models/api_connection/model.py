"""Smarter Connection Manifest."""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.connection.manifest.models.common.connection.model import (
    SAMConnectionCommon,
)

from .const import MANIFEST_KIND
from .spec import SAMApiConnectionSpec

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMApiConnection(SAMConnectionCommon):
    """The manifest of an ApiConnection: how to reach a web API, with which credential, and through which proxy."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMApiConnectionSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
