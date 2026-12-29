"""The manifest of a FileStore."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMFileStoreMetadata
from .spec import SAMFileStoreSpec
from .status import SAMFileStoreStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this section in the models' error messages."""


class SAMFileStore(AbstractSAMBase):
    """The manifest of a FileStore: a private folder in which an application keeps its files."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMFileStoreMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMFileStoreSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMFileStoreStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
