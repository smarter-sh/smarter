"""
The ``spec`` section of a Vectorstore manifest.

A Vectorstore is a vector database for retrieval-augmented generation (RAG): documents are
split into chunks, embedded with a Provider's embeddings model, and loaded into it, and
searched by meaning. It is either self-hosted, by Smarter on its Kubernetes cluster, or a
managed service reached through an ApiConnection.

.. code-block:: yaml

    spec:
      backend: qdrant            # qdrant or pinecone
      hosting: self_hosted       # self_hosted (qdrant only), or managed
      connection: null           # managed only: an ApiConnection with the service's URL and API key
      isActive: true
      index:
        dimension: 1536          # must be the embeddings model's
        metric: cosine           # cosine, euclidean or dotproduct
        deletionProtection: false
      embeddings:
        provider: openai         # a Provider with an OpenAI-compatible embeddings API
        model: text-embedding-3-small
        chunkSize: 1000          # characters per chunk
        chunkOverlap: 200
      selfHosted:                # self_hosted only
        storage: 10Gi
        cpu: 500m
        memory: 1Gi
      pinecone:                  # pinecone only
        cloud: aws
        region: us-east-1
      maintenance:
        snapshots: true          # Qdrant snapshots, or Pinecone backups, taken by Celery Beat
        snapshotIntervalHours: 24
        snapshotRetention: 7
"""

import os
import re
from typing import ClassVar, Literal, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.vectorstore.enum import (
    SmarterVectorStoreBackends,
    VectorstoreHosting,
    VectorstoreMetric,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    SmarterBasePydanticModel,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from ..const import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_CPU,
    DEFAULT_MEMORY,
    DEFAULT_QDRANT_IMAGE,
    DEFAULT_SNAPSHOT_INTERVAL_HOURS,
    DEFAULT_SNAPSHOT_RETENTION,
    DEFAULT_STORAGE,
    MANIFEST_KIND,
    MAX_DIMENSION,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""

QUANTITY = re.compile(r"^[0-9]+(\.[0-9]+)?(m|k|M|G|T|Ki|Mi|Gi|Ti)?$")
"""The format of a Kubernetes resource quantity, e.g. ``500m``, ``1Gi`` or ``10Gi``."""
IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/:@-]*$")
"""The characters of a container image reference, e.g. ``qdrant/qdrant:v1.19.1``."""

INDEX_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
"""The format of an index's name: lowercase letters, digits and hyphens, with no hyphen at either end."""


class SAMVectorstoreIndex(SmarterBasePydanticModel):
    """The Pinecone index, or Qdrant collection, that holds the vectors."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".index"

    name: Optional[str] = Field(
        default=None,
        max_length=45,
        description=(
            "The index or collection's name, in lowercase letters, digits and hyphens. "
            "Defaults to the manifest's name, with the account number for a managed service."
        ),
    )
    dimension: int = Field(
        ...,
        ge=1,
        le=MAX_DIMENSION,
        description="The number of dimensions of each vector, which the embeddings model determines.",
    )
    metric: Literal["cosine", "euclidean", "dotproduct"] = Field(
        default=VectorstoreMetric.COSINE.value,
        description="How the similarity of two vectors is measured: cosine, euclidean or dotproduct.",
    )
    deletionProtection: bool = Field(default=False, description="Whether Smarter refuses to destroy the database.")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the index name: lowercase letters, digits and hyphens.

        :param v: The name, or None for the default.
        :returns: The name.
        :raises SAMValidationError: If it has other characters.
        """
        if v is not None and not INDEX_NAME.match(v):
            raise SAMValidationError(f"index.name: '{v}' must be lowercase letters, digits and hyphens.")
        return v


class SAMVectorstoreEmbeddings(SmarterBasePydanticModel):
    """How documents and queries are split into chunks and converted to vectors."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".embeddings"

    provider: str = Field(
        ...,
        min_length=1,
        description="The name of a Provider with an OpenAI-compatible embeddings API, e.g. openai.",
    )
    model: str = Field(..., min_length=1, description="The embeddings model, e.g. text-embedding-3-small.")
    dimensions: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_DIMENSION,
        description=(
            "The number of dimensions to request from a model that supports several, e.g. text-embedding-3-small."
            " It must equal index.dimension."
        ),
    )
    chunkSize: int = Field(
        default=DEFAULT_CHUNK_SIZE, ge=100, le=8000, description="The number of characters in each chunk of a document."
    )
    chunkOverlap: int = Field(
        default=DEFAULT_CHUNK_OVERLAP,
        ge=0,
        le=2000,
        description="The number of characters that consecutive chunks have in common.",
    )
    batchSize: int = Field(
        default=DEFAULT_BATCH_SIZE,
        ge=1,
        le=1000,
        description="The number of chunks in each request to the embeddings API, and in each write to the database.",
    )

    @model_validator(mode="after")
    def validate_overlap(self) -> "SAMVectorstoreEmbeddings":
        """
        Validate that ``chunkOverlap`` is smaller than ``chunkSize``.

        :returns: The model.
        :raises SAMValidationError: If it is not.
        """
        if self.chunkOverlap >= self.chunkSize:
            raise SAMValidationError("embeddings.chunkOverlap: must be smaller than chunkSize.")
        return self


class SAMVectorstoreSelfHosted(SmarterBasePydanticModel):
    """The resources of the Qdrant server that Smarter runs on Kubernetes."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".selfHosted"

    image: str = Field(default=DEFAULT_QDRANT_IMAGE, description="The container image of the Qdrant server.")
    storage: str = Field(
        default=DEFAULT_STORAGE, description="The size of the volume that holds the vectors, e.g. 10Gi."
    )
    storageClass: Optional[str] = Field(
        default=None, description="The Kubernetes storage class of the volume. Defaults to the cluster's default class."
    )
    cpu: str = Field(default=DEFAULT_CPU, description="The CPU request of the server, e.g. 500m.")
    memory: str = Field(default=DEFAULT_MEMORY, description="The memory request of the server, e.g. 1Gi.")

    @field_validator("storage", "cpu", "memory")
    @classmethod
    def validate_quantity(cls, v: str) -> str:
        """
        Validate a Kubernetes quantity, e.g. ``500m``, ``1Gi`` or ``10Gi``.

        :param v: The quantity.
        :returns: The quantity.
        :raises SAMValidationError: If it is not a Kubernetes quantity.
        """
        if not QUANTITY.match(v):
            raise SAMValidationError(f"selfHosted: '{v}' is not a Kubernetes quantity, e.g. 500m, 1Gi or 10Gi.")
        return v

    @field_validator("image")
    @classmethod
    def validate_image(cls, v: str) -> str:
        """
        Validate a container image reference.

        :param v: The image.
        :returns: The image.
        :raises SAMValidationError: If it is not a container image reference.
        """
        if not IMAGE.match(v):
            raise SAMValidationError(f"selfHosted.image: '{v}' is not a container image reference.")
        return v


class SAMVectorstorePinecone(SmarterBasePydanticModel):
    """The cloud and region in which Pinecone runs a serverless index."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".pinecone"

    cloud: Literal["aws", "gcp", "azure"] = Field(
        default="aws", description="The cloud in which the index runs: aws, gcp or azure."
    )
    region: str = Field(
        default="us-east-1", min_length=1, description="The cloud region in which the index runs, e.g. us-east-1."
    )


class SAMVectorstoreMaintenance(SmarterBasePydanticModel):
    """The snapshots that Smarter takes of a Vectorstore."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".maintenance"

    snapshots: bool = Field(
        default=True, description="Whether to take snapshots of a Qdrant database, or backups of a Pinecone one."
    )
    snapshotIntervalHours: int = Field(
        default=DEFAULT_SNAPSHOT_INTERVAL_HOURS,
        ge=1,
        le=24 * 30,
        description="The number of hours between snapshots.",
    )
    snapshotRetention: int = Field(
        default=DEFAULT_SNAPSHOT_RETENTION,
        ge=1,
        le=100,
        description="The number of snapshots to keep. Older ones are deleted.",
    )


class SAMVectorstoreSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of a Vectorstore manifest: the database, where it runs, and how text becomes vectors."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    backend: Literal["qdrant", "pinecone"] = Field(..., description="The vector database: qdrant or pinecone.")
    hosting: Literal["self_hosted", "managed"] = Field(
        default=VectorstoreHosting.MANAGED.value,
        description=(
            "Where the database runs: self_hosted, on the platform's Kubernetes cluster (qdrant only), or "
            "managed, at a cloud service that Smarter reaches through the ApiConnection in connection."
        ),
    )
    connection: Optional[str] = Field(
        default=None,
        description=(
            "The name of the ApiConnection with the URL and API key of the cloud service, e.g. "
            "https://api.pinecone.io or the URL of a Qdrant Cloud cluster. Only with managed hosting."
        ),
    )
    isActive: bool = Field(default=True, description="Whether the Vectorstore can be used.")
    index: SAMVectorstoreIndex = Field(..., description="The index, or collection, that holds the vectors.")
    embeddings: SAMVectorstoreEmbeddings = Field(
        ..., description="How documents and queries are split into chunks and converted to vectors."
    )
    selfHosted: Optional[SAMVectorstoreSelfHosted] = Field(
        default=None, description="The resources of the Qdrant server. Only with self_hosted hosting."
    )
    pinecone: Optional[SAMVectorstorePinecone] = Field(
        default=None, description="The cloud and region of the index. Only with the pinecone backend."
    )
    maintenance: SAMVectorstoreMaintenance = Field(
        default_factory=SAMVectorstoreMaintenance, description="The snapshots that Smarter takes of the database."
    )

    @model_validator(mode="after")
    def validate_hosting(self) -> "SAMVectorstoreSpec":
        """
        Validate the combination of backend, hosting, connection, selfHosted, pinecone and embeddings.dimensions.

        A self-hosted database must be Qdrant, and has no connection. A managed one requires a connection.
        ``selfHosted`` and ``pinecone`` apply only to the databases that they describe, and ``embeddings.dimensions``
        must equal ``index.dimension``.

        :returns: The model.
        :raises SAMValidationError: If the combination is not valid.
        """
        self_hosted = self.hosting == VectorstoreHosting.SELF_HOSTED.value
        if self_hosted and self.backend != SmarterVectorStoreBackends.QDRANT.value:
            raise SAMValidationError(f"hosting: {self.backend} cannot be self_hosted. Use managed.")
        if self_hosted and self.connection:
            raise SAMValidationError("connection: only a managed database has one. Smarter runs a self_hosted one.")
        if not self_hosted and not self.connection:
            raise SAMValidationError("connection: a managed database requires an ApiConnection.")
        if self.selfHosted is not None and not self_hosted:
            raise SAMValidationError("selfHosted: applies only when hosting is self_hosted.")
        if self.pinecone is not None and self.backend != SmarterVectorStoreBackends.PINECONE.value:
            raise SAMValidationError("pinecone: applies only when backend is pinecone.")
        if self.embeddings.dimensions is not None and self.embeddings.dimensions != self.index.dimension:
            raise SAMValidationError(
                f"embeddings.dimensions: {self.embeddings.dimensions} must equal index.dimension, {self.index.dimension}."
            )
        return self


__all__ = [
    "SAMVectorstoreEmbeddings",
    "SAMVectorstoreIndex",
    "SAMVectorstoreMaintenance",
    "SAMVectorstorePinecone",
    "SAMVectorstoreSelfHosted",
    "SAMVectorstoreSpec",
]
