"""
The Pydantic model of the read-only ``status`` section of a Vectorstore manifest.

``describe`` returns it, with the progress of the last deploy, which
:class:`smarter.apps.backoffice.vectorstore.deployment.VectorstoreDeploymentState` records with the same conditions.
"""

import datetime
import os
from typing import ClassVar, List, Literal, Optional

from pydantic import BaseModel, Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""

VectorstoreConditionTypeValue = Literal["Credentials", "Volume", "Server", "Index"]
"""The types of the conditions of a deploy.

See :class:`SAMVectorstoreCondition`.
"""

VectorstoreConditionStatusValue = Literal["True", "False", "Unknown"]
"""The statuses of a condition: met, not met, or not known."""


class SAMVectorstoreCondition(BaseModel):
    """
    One of the things that a Vectorstore's database needs before it is ready, and whether it has it.

    A deploy has several independent points of failure, e.g. a refused api key, a volume that isn't
    bound, or a server whose image can't be pulled. Each is a condition, as in Kubernetes: its
    ``status`` is ``True`` when it is met, ``False`` when it isn't, and ``Unknown`` before it is
    checked. A Pinecone or Qdrant Cloud Vectorstore has the conditions ``Credentials`` and ``Index``,
    and a self-hosted one also ``Volume`` and ``Server``.

    Read only.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.condition"

    type: VectorstoreConditionTypeValue = Field(
        description="The requirement that the condition describes: Credentials, Volume, Server or Index."
    )
    status: VectorstoreConditionStatusValue = Field(
        description="Whether the requirement is met: True, False, or Unknown until it is checked."
    )
    reason: str = Field(
        default="", description="The reason for the status, as one word, e.g. Bound or ImagePullBackOff."
    )
    message: str = Field(default="", description="The reason for the status, as a sentence.")
    lastTransitionTime: Optional[datetime.datetime] = Field(default=None, description="When the status last changed.")


class SAMVectorstoreStatus(AbstractSAMStatusBase):
    """
    The state, address and contents of a Vectorstore.

    Read only.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.")
    username: str = Field(description=f"The username of the {MANIFEST_KIND}'s owner. Read only.")
    vectorstoreStatus: str = Field(
        description="The state of the Vectorstore: pending, provisioning, ready, stopped, failed or deleting. Read only."
    )
    message: Optional[str] = Field(
        default=None,
        description="What a deploy in progress is waiting for, or why the last one failed. Read only.",
    )
    conditions: List[SAMVectorstoreCondition] = Field(
        default_factory=list,
        description="The requirements that the database must meet to be ready, as of the last deploy or check. Read only.",
    )
    attempt: Optional[int] = Field(
        default=None, description="The number of times that the last deploy has checked the database. Read only."
    )
    maxAttempts: Optional[int] = Field(
        default=None, description="The number of checks after which a deploy fails. Read only."
    )
    nextRetryAt: Optional[datetime.datetime] = Field(
        default=None, description="When a deploy in progress checks the database again. Read only."
    )
    lastError: Optional[str] = Field(
        default=None,
        description="The last error of the last deploy, even if a later attempt succeeded. Read only.",
    )
    indexName: Optional[str] = Field(
        default=None, description="The name of the Pinecone index or Qdrant collection. Read only."
    )
    endpoint: Optional[str] = Field(default=None, description="The URL of the database. Read only.")
    apiKeySecret: Optional[str] = Field(
        default=None, description="The name of the Secret that holds the API key of a self-hosted database. Read only."
    )
    vectorCount: int = Field(
        default=0, description="The number of vectors in the database at lastCheckedAt. Read only."
    )
    documentCount: int = Field(default=0, description="The number of documents that have been loaded. Read only.")
    snapshotCount: int = Field(default=0, description="The number of snapshots or backups that are kept. Read only.")
    deployedAt: Optional[datetime.datetime] = Field(
        default=None, description="When the Vectorstore was deployed. Read only."
    )
    lastCheckedAt: Optional[datetime.datetime] = Field(
        default=None, description="When Smarter last checked the database. Read only."
    )
    lastSnapshotAt: Optional[datetime.datetime] = Field(
        default=None, description="When the last snapshot was taken. Read only."
    )
    lastMaintenanceAt: Optional[datetime.datetime] = Field(
        default=None, description="When maintenance last ran. Read only."
    )


__all__ = [
    "SAMVectorstoreCondition",
    "SAMVectorstoreStatus",
    "VectorstoreConditionStatusValue",
    "VectorstoreConditionTypeValue",
]
