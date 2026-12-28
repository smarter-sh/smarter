"""
The ``spec`` section of an LLMHostCompute manifest.

An LLMHostCompute is a kind of node that LLMHosts run on, and the node group of those nodes:
on AWS, one EKS managed node group of one instance type. Applying the manifest stores it; Smarter
creates the node group when an LLMHost first needs one of its nodes, adds and removes nodes as
LLMHosts are launched and destroyed, and deletes the node group when the LLMHostCompute is deleted.

An LLMHost chooses an LLMHostCompute with ``spec.compute``, and its pods run only on that node
group's nodes. Its ``spec.resources`` must fit the node.

.. code-block:: yaml

    spec:
      node:
        instanceType: g6.2xlarge                # the cloud's instance type
        cpu: 8                                  # vCPUs
        memoryGb: 32                            # GiB
        gpu:
          type: L4
          count: 1
          memoryGb: 24                          # per GPU
        diskSizeGb: 100                         # container images; weights are on their own volumes
      nodeGroup:
        maxNodes: 4                             # the most nodes that Smarter adds
      cost:
        perHour: 0.9776                         # of one node, e.g. its on-demand price
"""

import os
from decimal import Decimal
from typing import ClassVar, Optional

from pydantic import ConfigDict, Field

from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)

from .const import (
    DEFAULT_CURRENCY,
    DEFAULT_DISK_SIZE_GB,
    DEFAULT_MAX_NODES,
    MANIFEST_KIND,
    MAX_NODES,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``LLMHostCompute.spec``."""


class LLMHostComputeBaseModel(AbstractSAMSpecBase):
    """Base class of the LLMHostCompute spec's blocks.

    Unknown fields are rejected, to catch typos.
    """

    model_config = ConfigDict(extra="forbid")


class SAMLLMHostComputeGpu(LLMHostComputeBaseModel):
    """The GPUs of a node."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".node.gpu"

    type: str = Field(..., description="The GPU model, e.g. L4, A10G, H100-80GB.")
    count: int = Field(..., ge=1, le=16, description="The number of GPUs of each node.")
    memoryGb: int = Field(..., ge=1, description="The memory of one GPU, in GB.")
    resource: str = Field(
        default="nvidia.com/gpu",
        description="The Kubernetes extended resource that advertises the GPUs.",
    )


class SAMLLMHostComputeNode(LLMHostComputeBaseModel):
    """The instance type of a node, and its CPUs, memory and GPUs."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".node"

    instanceType: str = Field(..., description="The cloud's instance type, e.g. g6.2xlarge.")
    cpu: int = Field(..., ge=1, description="The number of vCPUs of the node.")
    memoryGb: int = Field(..., ge=1, description="The memory of the node, in GiB.")
    gpu: Optional[SAMLLMHostComputeGpu] = Field(
        default=None, description="The GPUs of the node. Omitted for a node without GPUs."
    )
    diskSizeGb: int = Field(
        default=DEFAULT_DISK_SIZE_GB,
        ge=20,
        description=(
            "The size of the node's root volume, in GiB, which holds the container images. The model weights are "
            "on the LLMHosts' own volumes."
        ),
    )
    capacityType: str = Field(
        default="ON_DEMAND",
        pattern=r"^(ON_DEMAND|SPOT)$",
        description="The purchase option of the instances: ON_DEMAND or SPOT.",
    )
    amiType: Optional[str] = Field(
        default=None,
        description=(
            "The EKS AMI type of the node, e.g. AL2023_x86_64_NVIDIA. Defaults to the NVIDIA type for a node with"
            " GPUs, and otherwise to the standard one."
        ),
    )


class SAMLLMHostComputeNodeGroup(LLMHostComputeBaseModel):
    """The node group that Smarter creates for the nodes, and its limits."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".nodeGroup"

    maxNodes: int = Field(
        default=DEFAULT_MAX_NODES,
        ge=1,
        le=MAX_NODES,
        description="The largest number of nodes to which Smarter scales the node group.",
    )
    subnetIds: list[str] = Field(
        default_factory=list,
        description=(
            "The node group's subnets. Defaults to the platform's. One "
            "subnet keeps the nodes in one availability zone, with the LLMHosts' model volumes."
        ),
    )


class SAMLLMHostComputeCost(LLMHostComputeBaseModel):
    """The price of a node, from which Smarter estimates the cost of each LLMHost."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".cost"

    perHour: Optional[Decimal] = Field(
        default=None,
        ge=0,
        description="The price of one node per hour, e.g. its on-demand price.",
    )
    currency: str = Field(default=DEFAULT_CURRENCY, description="The ISO 4217 code of the price's currency, e.g. USD.")


class SAMLLMHostComputeSpec(LLMHostComputeBaseModel, AbstractSAMOwnedSpecBase):
    """The ``spec`` of an LLMHostCompute manifest: the node, its node group and its price."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    node: SAMLLMHostComputeNode = Field(
        ..., description="The instance type of each node, and its CPUs, memory and GPUs."
    )
    nodeGroup: SAMLLMHostComputeNodeGroup = Field(
        default_factory=SAMLLMHostComputeNodeGroup,
        description="The node group that Smarter creates for the nodes, and its limits.",
    )
    cost: SAMLLMHostComputeCost = Field(
        default_factory=SAMLLMHostComputeCost,
        description="The price of a node, from which Smarter estimates the cost of each LLMHost.",
    )


__all__ = [
    "SAMLLMHostComputeCost",
    "SAMLLMHostComputeGpu",
    "SAMLLMHostComputeNode",
    "SAMLLMHostComputeNodeGroup",
    "SAMLLMHostComputeSpec",
]
