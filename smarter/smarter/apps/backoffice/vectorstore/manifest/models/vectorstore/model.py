"""
The Pydantic model of a Vectorstore manifest, which has a ``metadata``, a ``spec`` and a ``status`` section.

The broker, :mod:`smarter.apps.backoffice.vectorstore.manifest.brokers.vectorstore`, validates the manifests that it
applies with this model, and creates those that it returns from it.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMVectorstoreMetadata
from .spec import SAMVectorstoreSpec
from .status import SAMVectorstoreStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this section in the models' error messages."""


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
