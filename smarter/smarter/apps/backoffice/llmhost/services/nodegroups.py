"""
Manages the cloud's node groups, i.e. groups of identical nodes, one per LLMHostCompute.

The service layer manages node groups only through :class:`NodeGroupBackend`, so that it can be tested with
:class:`InMemoryNodeGroupBackend`, and so that another cloud is a new backend.

:class:`EKSNodeGroupBackend`, the default, manages EKS managed node groups of the platform's cluster,
``smarter_settings.subsystem_k8s_cluster_name``:

- It creates a node group with the EKS API, starting at 0 nodes, and scales it up by raising its desired size.
- It removes a node by terminating that node's instance in the node group's Auto Scaling group, and lowering its desired
  size, as the Kubernetes Cluster Autoscaler does. Lowering the desired size alone would let the Auto Scaling group
  choose which instance to terminate, which could be a busy one.
- A node group's IAM role and subnets are ``smarter_settings.app_llmhost_node_role_arn`` and
  ``smarter_settings.app_llmhost_node_subnet_ids`` if they are set, else those of the cluster's first managed node group
  that Smarter did not create, i.e. the one that Smarter runs on.

Smarter's IAM identity requires: ``eks:CreateNodegroup``, ``eks:DescribeNodegroup``, ``eks:ListNodegroups``,
``eks:UpdateNodegroupConfig``, ``eks:DeleteNodegroup``, ``eks:TagResource``,
``autoscaling:TerminateInstanceInAutoScalingGroup``, and ``iam:PassRole`` on the node role.
"""

import copy
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Optional

from smarter.apps.backoffice.llmhost.const import LABEL_COMPUTE
from smarter.apps.backoffice.llmhost.models.compute import (
    LLMHostCompute,
    LLMHostComputeNodeGroupStatus,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest import running_unit_tests

from .exceptions import LLMHostComputeError

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING])

NodeGroupStatus = LLMHostComputeNodeGroupStatus
TAINT_EFFECTS = {"NoSchedule": "NO_SCHEDULE", "NoExecute": "NO_EXECUTE", "PreferNoSchedule": "PREFER_NO_SCHEDULE"}
"""Amazon EKS's name of each effect of a Kubernetes taint."""


@dataclass
class NodeGroup:
    """
    A node group, as the cloud reports it.

    :ivar name: Its name.
    :ivar status: Its status, a :class:`~smarter.apps.backoffice.llmhost.models.compute.LLMHostComputeNodeGroupStatus`
        value.
    :ivar desired: Its desired size.
    :ivar max_nodes: Its maximum size.
    :ivar issues: The health issues that the cloud reports, each with its code and message.
    """

    name: str
    status: str
    desired: int
    max_nodes: int
    issues: list[str] = field(default_factory=list)


class NodeGroupBackend(ABC):
    """
    The operations that the service layer needs on the cloud's node groups.

    They describe, create, scale and delete an LLMHostCompute's node group, and remove one of its nodes.
    """

    @property
    @abstractmethod
    def ready(self) -> bool:
        """Return whether the cloud is reachable."""

    @abstractmethod
    def describe(self, compute: LLMHostCompute) -> Optional[NodeGroup]:
        """
        Return the compute's node group.

        :param compute: The LLMHostCompute.
        :returns: The node group, or None if it does not exist.
        :raises LLMHostComputeError: If the cloud refuses.
        """

    @abstractmethod
    def create(self, compute: LLMHostCompute, desired: int) -> NodeGroup:
        """
        Create the compute's node group, with ``desired`` nodes.

        :param compute: The LLMHostCompute.
        :param desired: The node group's desired size.
        :returns: The new node group.
        :raises LLMHostComputeError: if the cloud refuses.
        """

    @abstractmethod
    def scale(self, compute: LLMHostCompute, desired: int) -> None:
        """
        Set the node group's desired size, and its maximum size to the compute's max_nodes.

        :param compute: The LLMHostCompute.
        :param desired: The node group's desired size.
        :raises LLMHostComputeError: if the cloud refuses.
        """

    @abstractmethod
    def remove_node(self, compute: LLMHostCompute, provider_id: str) -> None:
        """
        Terminate one node, by its Kubernetes providerID, and lower the desired size by one.

        :param compute: The LLMHostCompute whose node group has the node.
        :param provider_id: The Node's ``spec.providerID``, e.g. ``aws:///us-east-1a/i-0abc``.
        :raises LLMHostComputeError: if the cloud refuses.
        """

    @abstractmethod
    def delete(self, nodegroup_name: str) -> None:
        """
        Delete a node group, and its nodes.

        Idempotent. It takes the node group's name, :attr:`LLMHostCompute.nodegroup_name`, rather than the
        compute, because the compute has been deleted when the ``delete_llmhost_nodegroup`` task runs.

        :param nodegroup_name: The node group's name.
        :raises LLMHostComputeError: if the cloud refuses.
        """


def instance_id(provider_id: str) -> str:
    """
    Return the EC2 instance id of a node.

    .. code-block:: python

        instance_id("aws:///us-east-1a/i-0abc")  # "i-0abc"

    :param provider_id: The Node's ``spec.providerID``.
    :returns: The instance id.
    :raises LLMHostComputeError: If it is not that of an EC2 instance.
    """
    instance = provider_id.rstrip("/").rsplit("/", 1)[-1]
    if not instance.startswith("i-"):
        raise LLMHostComputeError(f"{provider_id} is not the providerID of an EC2 instance.")
    return instance


class EKSNodeGroupBackend(NodeGroupBackend):
    """
    EKS managed node groups of the platform's cluster.

    It creates its boto3 clients from the platform's AWS session, on first use. In unit tests it refuses to, because the
    credentials are real, and node groups cost money.

    :param cluster_name: The EKS cluster's name. Defaults to the platform's.
    :param eks_client: A boto3 EKS client, e.g. a mock.
    :param autoscaling_client: A boto3 Auto Scaling client, e.g. a mock.
    """

    def __init__(self, cluster_name: Optional[str] = None, eks_client=None, autoscaling_client=None):
        self.cluster_name = cluster_name or smarter_settings.subsystem_k8s_cluster_name
        self._eks = eks_client
        self._autoscaling = autoscaling_client
        self._defaults: Optional[tuple[str, list[str]]] = None

    def _session(self):
        """
        Return the AWS provider's boto3 session.

        :returns: The session.
        :raises LLMHostComputeError: In unit tests, or if the cloud provider isn't AWS, or isn't configured.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.infrastructure.providers.aws import AWSProvider
        from smarter.apps.core.infrastructure.services import infrastructure

        if running_unit_tests():
            # a safety net: the platform's AWS credentials are real, and node groups cost money.
            raise LLMHostComputeError(
                "EKSNodeGroupBackend is disabled in tests. Install an InMemoryNodeGroupBackend with configure_nodegroups()."
            )

        provider = infrastructure.provider
        if not isinstance(provider, AWSProvider):
            raise LLMHostComputeError(f"EKS node groups require the AWS cloud provider, not {provider.name}.")
        if not provider.ready or provider.session is None:
            raise LLMHostComputeError("AWS is not configured, so node groups cannot be managed.")
        return provider.session

    @property
    def eks(self):
        """Return the boto3 EKS client, created from the AWS provider's session on first use."""
        if self._eks is None:
            self._eks = self._session().client("eks")
        return self._eks

    @property
    def autoscaling(self):
        """Return the boto3 Auto Scaling client, created from the AWS provider's session on first use."""
        if self._autoscaling is None:
            self._autoscaling = self._session().client("autoscaling")
        return self._autoscaling

    @property
    def ready(self) -> bool:
        """Return whether the cluster name is set and AWS is configured, so that node groups can be managed."""
        try:
            return bool(self.cluster_name) and self.eks is not None
        except LLMHostComputeError:
            return False

    def _call(self, operation: str, method: Callable[..., SmarterDictType], **kwargs) -> SmarterDictType:
        """
        Call the AWS api, and convert its errors.

        :param operation: The operation's name, for the error message, e.g. ``eks:DescribeNodegroup``.
        :param method: The boto3 client's method.
        :param kwargs: The method's arguments.
        :returns: The response.
        :raises LLMHostComputeError: If the call fails, except for a ``ResourceNotFoundException``, which is raised as
            it is.
        """
        try:
            return method(**kwargs)
        except Exception as e:  # pylint: disable=broad-except
            if type(e).__name__ == "ResourceNotFoundException":
                raise
            raise LLMHostComputeError(f"{operation} failed: {e}") from e

    def describe(self, compute: LLMHostCompute) -> Optional[NodeGroup]:
        """
        Describe the compute's EKS node group: its status, size and health issues.

        Calls eks:DescribeNodegroup.

        :param compute: The LLMHostCompute.
        :returns: The node group, or None if it does not exist.
        :raises LLMHostComputeError: if the call fails otherwise.
        """
        try:
            response = self._call(
                "eks:DescribeNodegroup",
                self.eks.describe_nodegroup,
                clusterName=self.cluster_name,
                nodegroupName=compute.nodegroup_name,
            )
        except Exception as e:  # pylint: disable=broad-except
            if type(e).__name__ == "ResourceNotFoundException":
                return None
            raise
        nodegroup = response["nodegroup"]
        scaling = nodegroup.get("scalingConfig", {})
        health = nodegroup.get("health", {})
        issues = []
        for issue in health.get("issues", []):
            issues.append(f"{issue.get('code')}: {issue.get('message')}")
        return NodeGroup(
            name=nodegroup["nodegroupName"],
            status=nodegroup["status"],
            desired=int(scaling.get("desiredSize", 0)),
            max_nodes=int(scaling.get("maxSize", 0)),
            issues=issues,
        )

    def defaults(self) -> tuple[str, list[str]]:
        """
        Return the node role and the subnets of new node groups.

        They are the ``app_llmhost_node_role_arn`` and ``app_llmhost_node_subnet_ids`` settings. Those that aren't set
        are copied from the cluster's first node group whose name doesn't start with ``smarter-``, and cached.

        :returns: The role's ARN, and the subnets' ids.
        :raises LLMHostComputeError: If the cluster has no such node group, or AWS refuses.
        """
        if self._defaults is not None:
            return self._defaults
        role = smarter_settings.app_llmhost_node_role_arn
        subnets = list(smarter_settings.app_llmhost_node_subnet_ids or [])
        if not role or not subnets:
            names = self._call("eks:ListNodegroups", self.eks.list_nodegroups, clusterName=self.cluster_name)
            platform = [name for name in names.get("nodegroups", []) if not name.startswith("smarter-")]
            if not platform:
                raise LLMHostComputeError(
                    f"EKS cluster {self.cluster_name} has no node group to copy the node role and subnets from. "
                    "Set SMARTER_APP_LLMHOST_NODE_ROLE_ARN and SMARTER_APP_LLMHOST_NODE_SUBNET_IDS."
                )
            nodegroup = self._call(
                "eks:DescribeNodegroup",
                self.eks.describe_nodegroup,
                clusterName=self.cluster_name,
                nodegroupName=platform[0],
            )["nodegroup"]
            role = role or nodegroup["nodeRole"]
            subnets = subnets or list(nodegroup["subnets"])
        self._defaults = (role, subnets)
        return self._defaults

    def create(self, compute: LLMHostCompute, desired: int) -> NodeGroup:
        """
        Create the compute's EKS managed node group: its instance type, AMI, disk, taint, labels and tags.

        Calls eks:CreateNodegroup, which starts billable EC2 instances.

        :param compute: The LLMHostCompute.
        :param desired: The node group's desired size.
        :returns: The node group, ``CREATING``.
        :raises LLMHostComputeError: if the call fails.
        """
        role, subnets = self.defaults()
        taint = compute.taint
        eks_taint = {"key": taint["key"], "value": taint["value"], "effect": TAINT_EFFECTS[taint["effect"]]}
        self._call(
            "eks:CreateNodegroup",
            self.eks.create_nodegroup,
            clusterName=self.cluster_name,
            nodegroupName=compute.nodegroup_name,
            scalingConfig={"minSize": 0, "maxSize": compute.max_nodes, "desiredSize": desired},
            diskSize=compute.disk_size_gb,
            subnets=list(compute.subnet_ids or subnets),
            instanceTypes=[compute.instance_type],
            amiType=compute.ami_type,
            nodeRole=role,
            capacityType=compute.capacity_type,
            labels={LABEL_COMPUTE: compute.name},
            taints=[eks_taint],
            tags={
                "smarter.sh/compute": compute.name,
                "smarter.sh/environment": str(smarter_settings.environment),
                "smarter.sh/managed-by": smarter_settings.platform_name,
            },
        )
        logger.info(
            "created node group %s with %s nodes",
            compute.nodegroup_name,
            desired,
        )
        return NodeGroup(compute.nodegroup_name, NodeGroupStatus.CREATING, desired, compute.max_nodes)

    def scale(self, compute: LLMHostCompute, desired: int) -> None:
        """
        Set the EKS node group's desired and maximum size. Calls eks:UpdateNodegroupConfig.

        :param compute: The LLMHostCompute.
        :param desired: The node group's desired size.
        :raises LLMHostComputeError: if the call fails.
        """
        self._call(
            "eks:UpdateNodegroupConfig",
            self.eks.update_nodegroup_config,
            clusterName=self.cluster_name,
            nodegroupName=compute.nodegroup_name,
            scalingConfig={"minSize": 0, "maxSize": compute.max_nodes, "desiredSize": desired},
        )
        logger.info(
            "scaled node group %s to %s nodes",
            compute.nodegroup_name,
            desired,
        )

    def remove_node(self, compute: LLMHostCompute, provider_id: str) -> None:
        """
        Terminate one node's EC2 instance, and lower its Auto Scaling group's desired capacity by one.

        Calls autoscaling:TerminateInstanceInAutoScalingGroup.

        :param compute: The LLMHostCompute whose node group has the node.
        :param provider_id: The Node's ``spec.providerID``.
        :raises LLMHostComputeError: if ``provider_id`` is not an EC2 instance's, or the call fails.
        """
        instance = instance_id(provider_id)
        self._call(
            "autoscaling:TerminateInstanceInAutoScalingGroup",
            self.autoscaling.terminate_instance_in_auto_scaling_group,
            InstanceId=instance,
            ShouldDecrementDesiredCapacity=True,
        )
        logger.info(
            "removed node %s from node group %s",
            instance,
            compute.nodegroup_name,
        )

    def delete(self, nodegroup_name: str) -> None:
        """
        Delete an EKS node group, and so its nodes.

        Calls eks:DeleteNodegroup.

        A node group that does not exist is not an error.

        :param nodegroup_name: The node group's name.
        :raises LLMHostComputeError: if the call fails otherwise.
        """
        try:
            self._call(
                "eks:DeleteNodegroup",
                self.eks.delete_nodegroup,
                clusterName=self.cluster_name,
                nodegroupName=nodegroup_name,
            )
        except Exception as e:  # pylint: disable=broad-except
            if type(e).__name__ != "ResourceNotFoundException":
                raise
        logger.info("deleted node group %s", nodegroup_name)


class InMemoryNodeGroupBackend(NodeGroupBackend):
    """
    Node groups in memory, for tests and local development.

    A node group is created ``ACTIVE``. :meth:`join_nodes` simulates the cloud starting the
    nodes that the desired size asks for, as Kubernetes Node resources in an
    :class:`~smarter.apps.backoffice.llmhost.services.cluster.InMemoryClusterBackend`.
    """

    def __init__(self, ready: bool = True):
        """
        Initialize a cloud without node groups.

        :param ready: Whether the simulated cloud is reachable.
        """
        self._ready = ready
        self.nodegroups: dict[str, NodeGroup] = {}
        self.created: list[str] = []
        self.removed: list[str] = []
        self.deleted: list[str] = []
        self.fail: Optional[str] = None

    @property
    def ready(self) -> bool:
        """Return whether the simulated cloud is reachable.

        Tests set it to simulate an outage.
        """
        return self._ready

    @ready.setter
    def ready(self, value: bool) -> None:
        """
        Set whether the simulated cloud is reachable.

        :param value: Whether it is reachable.
        """
        self._ready = value

    def _check(self) -> None:
        """
        Raise the error that :attr:`fail` simulates, if it is set.

        :raises LLMHostComputeError: If :attr:`fail` is set, with its text.
        """
        if self.fail:
            raise LLMHostComputeError(self.fail)

    def describe(self, compute: LLMHostCompute) -> Optional[NodeGroup]:
        """
        Return a copy of the compute's stored node group, or None.

        :param compute: The LLMHostCompute.
        :returns: The node group, or None.
        :raises LLMHostComputeError: if :attr:`fail` is set.
        """
        self._check()
        nodegroup = self.nodegroups.get(compute.nodegroup_name)
        return copy.deepcopy(nodegroup)

    def create(self, compute: LLMHostCompute, desired: int) -> NodeGroup:
        """
        Store an ``ACTIVE`` node group for the compute, and record its name in :attr:`created`.

        :param compute: The LLMHostCompute.
        :param desired: The node group's desired size.
        :returns: A copy of the node group.
        :raises LLMHostComputeError: if :attr:`fail` is set.
        """
        self._check()
        nodegroup = NodeGroup(compute.nodegroup_name, NodeGroupStatus.ACTIVE, desired, compute.max_nodes)
        self.nodegroups[nodegroup.name] = nodegroup
        self.created.append(nodegroup.name)
        return copy.deepcopy(nodegroup)

    def scale(self, compute: LLMHostCompute, desired: int) -> None:
        """
        Set the stored node group's desired size, and its maximum to the compute's max_nodes.

        :param compute: The LLMHostCompute.
        :param desired: The node group's desired size.
        :raises LLMHostComputeError: if :attr:`fail` is set.
        :raises KeyError: if the node group does not exist.
        """
        self._check()
        nodegroup = self.nodegroups[compute.nodegroup_name]
        nodegroup.desired = desired
        nodegroup.max_nodes = compute.max_nodes

    def remove_node(self, compute: LLMHostCompute, provider_id: str) -> None:
        """
        Lower the stored node group's desired size by one, and record the node in :attr:`removed`.

        :param compute: The LLMHostCompute.
        :param provider_id: The Node's ``spec.providerID``.
        :raises LLMHostComputeError: if :attr:`fail` is set.
        """
        self._check()
        self.nodegroups[compute.nodegroup_name].desired -= 1
        self.removed.append(provider_id)

    def delete(self, nodegroup_name: str) -> None:
        """
        Remove the stored node group, if any, and record its name in :attr:`deleted`.

        :param nodegroup_name: The node group's name.
        :raises LLMHostComputeError: if :attr:`fail` is set.
        """
        self._check()
        self.nodegroups.pop(nodegroup_name, None)
        self.deleted.append(nodegroup_name)


_nodegroup_factory: Optional[Callable[[], NodeGroupBackend]] = None


def configure_nodegroups(factory: Optional[Callable[[], NodeGroupBackend]]) -> None:
    """
    Set the factory of the node group backend that :func:`get_nodegroups` returns.

    Tests use it to install an :class:`InMemoryNodeGroupBackend`.

    :param factory: A function that returns the backend, or None to restore the default, :class:`EKSNodeGroupBackend`.
    """
    global _nodegroup_factory  # pylint: disable=global-statement
    _nodegroup_factory = factory


def get_nodegroups() -> NodeGroupBackend:
    """
    Return the node group backend.

    :returns: The backend of the factory that :func:`configure_nodegroups` set, else an :class:`EKSNodeGroupBackend`.
    """
    if _nodegroup_factory is not None:
        return _nodegroup_factory()
    return EKSNodeGroupBackend()


__all__ = [
    "EKSNodeGroupBackend",
    "InMemoryNodeGroupBackend",
    "NodeGroup",
    "NodeGroupBackend",
    "configure_nodegroups",
    "get_nodegroups",
    "instance_id",
]
