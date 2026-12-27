"""The read-only ``status`` section of an LLMHostCompute manifest."""

import datetime
import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMLLMHostComputeStatus(AbstractSAMStatusBase):
    """
    The state of the node group of an LLMHostCompute.

    Read only. Besides ownership, it reports the node group, as of its most recent reconcile.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )
    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
    nodeGroupName: Optional[str] = Field(
        default=None, description="The name of the node group in the cloud. Read only."
    )
    nodeGroupStatus: Optional[str] = Field(
        default=None,
        description="The state of the node group, e.g. absent, CREATING or ACTIVE. Read only.",
    )
    desiredNodes: Optional[int] = Field(
        default=None, description="The number of nodes that the node group should have. Read only."
    )
    readyNodes: Optional[int] = Field(
        default=None, description="The number of nodes that have joined the cluster. Read only."
    )
    llmhosts: Optional[int] = Field(default=None, description="The LLMHosts that run on this compute. Read only.")
    message: Optional[str] = Field(
        default=None, description="The outcome of the last time that Smarter updated the node group. Read only."
    )
    lastReconciledAt: Optional[datetime.datetime] = Field(
        default=None, description="When Smarter last updated the node group. Read only."
    )
