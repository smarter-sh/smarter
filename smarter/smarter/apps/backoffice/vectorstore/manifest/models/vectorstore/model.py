"""The manifest of a Vectorstore."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMVectorstoreMetadata
from .spec import SAMVectorstoreSpec
from .status import SAMVectorstoreStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMVectorstore(AbstractSAMBase):
    """The manifest of a Vectorstore: a vector database of documents, which an LLM can search by meaning."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMVectorstoreMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMVectorstoreSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMVectorstoreStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )


__all__ = ["SAMVectorstore"]
