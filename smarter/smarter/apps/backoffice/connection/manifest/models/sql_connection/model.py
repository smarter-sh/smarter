"""The manifest of a SqlConnection."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.connection.manifest.models.common.connection.metadata import (
    SAMConnectionCommonMetadata,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.model import (
    SAMConnectionCommon,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.status import (
    SAMConnectionCommonStatus,
)

from .const import MANIFEST_KIND
from .spec import SAMSqlConnectionSpec

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMSqlConnection(SAMConnectionCommon):
    """The manifest of a SqlConnection: how to reach a SQL database that already exists."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMConnectionCommonMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMSqlConnectionSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMConnectionCommonStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
