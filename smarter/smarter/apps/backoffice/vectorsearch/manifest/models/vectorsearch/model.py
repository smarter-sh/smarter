"""The manifest of a Vectorsearch."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMVectorsearchMetadata
from .spec import SAMVectorsearchSpec
from .status import SAMVectorsearchStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this section in the models' error messages."""


class SAMVectorsearch(AbstractSAMBase):
    """The manifest of a Vectorsearch: a tool that searches a Vectorstore's documents by meaning."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMVectorsearchMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMVectorsearchSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMVectorsearchStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
