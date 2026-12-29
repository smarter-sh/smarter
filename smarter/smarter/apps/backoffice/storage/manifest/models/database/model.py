"""The manifest of a Database."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMDatabaseMetadata
from .spec import SAMDatabaseSpec
from .status import SAMDatabaseStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this section in the models' error messages."""


class SAMDatabase(AbstractSAMBase):
    """The manifest of a Database: a MariaDB database that Smarter creates and backs up for one application."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMDatabaseMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMDatabaseSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMDatabaseStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
