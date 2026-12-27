"""
The health of the platform's Kubernetes cluster, as its cloud provider reports it.

Kubernetes reports the health of pods and nodes. The cloud provider that runs the cluster reports what Kubernetes cannot
see: whether the control plane is healthy, whether each node group can launch its instances, whether each add-on (e.g.
``coredns`` or ``vpc-cni``) is healthy and has a newer version, and the provider's recommendations, such as EKS's
insights about the cluster's readiness for the next Kubernetes version.

This module defines the models of that report, which are the same for every cloud, and :func:`version_key`, which
compares the versions of add-ons.

**How it works**

For example, a member of staff asks an LLM why the cluster cannot add nodes:

1. The LLM calls the MCPServer's staff-only ``eks_status`` tool
   (:class:`~smarter.apps.backoffice.mcpserver.protocol.tools.status.EksStatusTool`).
2. The tool calls :meth:`~smarter.apps.core.infrastructure.providers.base.CloudProvider.get_kubernetes_cluster_health`.
   On AWS, :meth:`~smarter.apps.core.infrastructure.providers.aws.helpers.eks.AWSEks.get_cluster_health` reads the EKS
   API.
3. The result is a :class:`ClusterHealth`. One of its :class:`NodeGroupHealth` has the status ``DEGRADED``, and a
   :class:`HealthIssue` with the code ``AsgInstanceLaunchFailures`` and the provider's explanation.

The node groups, the add-ons and the insights are read separately. If one of them cannot be read, e.g. because the
platform's credentials may not list insights, it is named in :attr:`ClusterHealth.errors`, and the others are still
returned.
"""

import re
from typing import Optional

from pydantic import BaseModel, ConfigDict


class HealthIssue(BaseModel):
    """
    A problem that the cloud provider reports for the cluster, a node group or an add-on.

    The provider's description of each of them contains a list of issues, and one ``HealthIssue`` is created for each.
    For example, EKS reports ``Ec2LaunchTemplateNotFound`` for a node group whose launch template was deleted, and
    ``InsufficientNumberOfReplicas`` for an add-on whose pods are not running. A healthy resource has no issues.

    **Fields**

    - ``code``: the provider's identifier of the problem, which is stable, and suitable for a search in its
      documentation.
    - ``message``: the provider's explanation, or empty if it gave none.
    - ``resources``: the provider's ids of the affected resources, such as EC2 instances, or empty if it named none.
    """

    model_config = ConfigDict(frozen=True)

    code: str
    """The provider's code for the issue, e.g. ``AsgInstanceLaunchFailures``."""

    message: str = ""
    """The provider's explanation of the issue."""

    resources: tuple[str, ...] = ()
    """The provider's ids of the resources that the issue affects, e.g. EC2 instance ids."""


class NodeGroupHealth(BaseModel):
    """
    The state of a node group: a set of identical nodes that the cloud provider launches and replaces.

    One is created for each managed node group when the health of the cluster is read. It answers two questions: whether
    the provider can manage the group, and whether the group can grow.

    **Fields**

    - ``status``: the provider's status. ``DEGRADED`` means that the provider cannot manage the group, e.g. because it
      cannot launch instances; ``issues`` then explains why.
    - ``desired_size``, ``min_size`` and ``max_size``: the number of nodes that the group should have now, and the
      limits within which the cluster autoscaler may change it. A group whose desired size equals its maximum cannot
      make room for more pods. Each is None if the provider did not report it.
    - ``instance_types`` and ``capacity_type``: which instances the group launches, and whether they are ``ON_DEMAND``
      or ``SPOT``. AWS can reclaim a spot instance at short notice.
    - ``release_version``: the version of the nodes' machine image.
    - ``issues``: the problems that the provider reports, or empty for a healthy group.
    """

    name: str
    """The node group's name."""

    status: str = ""
    """The provider's status, e.g. ``ACTIVE``, ``UPDATING`` or ``DEGRADED``."""

    desired_size: Optional[int] = None
    """The number of nodes that the group runs now, as the autoscaler set it."""

    min_size: Optional[int] = None
    """The fewest nodes that the group may run."""

    max_size: Optional[int] = None
    """The most nodes that the group may run.

    A group at its maximum cannot add room for more pods.
    """

    instance_types: tuple[str, ...] = ()
    """The instance types that the group may launch, e.g. ``("t3.xlarge",)``."""

    capacity_type: str = ""
    """How the instances are bought: ``ON_DEMAND``, or ``SPOT``, which AWS can take back at short notice."""

    release_version: str = ""
    """The version of the nodes' image, e.g. an EKS optimized AMI release."""

    issues: tuple[HealthIssue, ...] = ()
    """The node group's health issues, or none."""


class AddonHealth(BaseModel):
    """
    The state of a cluster add-on: a component that the cloud provider installs and updates, such as ``coredns``.

    One is created for each add-on when the health of the cluster is read. It compares the installed version with the
    newest one that the provider offers for the cluster's Kubernetes version, so that outdated add-ons can be reported.

    **Fields**

    - ``version``: the installed version, e.g. ``v1.11.4-eksbuild.2``.
    - ``latest_version``: the newest compatible version, or None if it could not be read. ``update_available`` is then
      false, which does not mean that the add-on is up to date.
    - ``status``: the provider's status, e.g. ``ACTIVE``, ``UPDATING`` or ``DEGRADED``.
    - ``issues``: the problems that the provider reports, or empty for a healthy add-on.
    """

    name: str
    """The add-on's name, e.g. ``coredns``, ``kube-proxy`` or ``vpc-cni``."""

    version: str = ""
    """The add-on's installed version, e.g. ``v1.11.4-eksbuild.2``."""

    status: str = ""
    """The provider's status, e.g. ``ACTIVE``, ``DEGRADED`` or ``UPDATING``."""

    latest_version: Optional[str] = None
    """The newest version for the cluster's Kubernetes version, or None if it could not be read."""

    issues: tuple[HealthIssue, ...] = ()
    """The add-on's health issues, or none."""

    @property
    def update_available(self) -> bool:
        """
        Whether a newer version of the add-on is available for the cluster's Kubernetes version.

        :returns: True if ``latest_version`` is known and newer than ``version``. The versions are compared by their
            numbers (:func:`version_key`).
        """
        if not self.latest_version:
            return False
        latest = version_key(self.latest_version)
        installed = version_key(self.version)
        return latest > installed


class ClusterInsight(BaseModel):
    """
    A recommendation of the cloud provider about the cluster, such as an EKS insight.

    EKS regularly checks the cluster, for example for the use of APIs that the next Kubernetes version removes. Each
    check produces one insight, including the checks that pass, so a list of insights is not a list of problems:
    ``status`` distinguishes them.

    **Fields**

    - ``status``: the result of the check: ``PASSING``, ``WARNING``, ``ERROR`` or ``UNKNOWN``.
    - ``reason``: the provider's explanation of the result.
    - ``category``: the subject of the check, e.g. ``UPGRADE_READINESS`` or ``MISCONFIGURATION``.
    - ``kubernetes_version``: the version to which the check applies, usually the next one, or empty if it applies to
      none in particular.
    """

    name: str
    """The insight's name, e.g. "Deprecated APIs removed in Kubernetes v1.34"."""

    category: str = ""
    """The kind of insight, e.g. ``UPGRADE_READINESS`` or ``MISCONFIGURATION``."""

    status: str = ""
    """The result of the check: ``PASSING``, ``WARNING``, ``ERROR`` or ``UNKNOWN``."""

    reason: str = ""
    """Why the check has this result, in the provider's words."""

    kubernetes_version: str = ""
    """The Kubernetes version that the insight is about, e.g. the next one, or empty if it is about none."""


class ClusterHealth(BaseModel):
    """
    The health of the platform's Kubernetes cluster: its control plane, node groups, add-ons and insights.

    The platform's cloud provider creates one for each request for the cluster's health, and the MCPServer's staff-only
    ``eks_status`` tool returns it. A provider that can describe only the control plane leaves the lists empty.

    An empty list has two meanings: the cluster has no such part, or the part could not be read. ``errors``
    distinguishes them. For example, ``insights`` is empty and ``errors`` contains ``insights: AccessDeniedException``
    when the platform's credentials may not list insights.

    **Fields**

    - ``status``, ``version`` and ``platform_version``: the state of the control plane, its Kubernetes version, and the
      provider's own version of it.
    - ``issues``: the problems of the control plane only. Each node group and add-on has its own.
    - ``nodegroups``, ``addons`` and ``insights``: the other parts of the report.
    - ``errors``: the parts that could not be read, each with the provider's error code.
    """

    name: str = ""
    """The cluster's name."""

    status: str = ""
    """The control plane's status, e.g. ``ACTIVE``, ``UPDATING`` or ``FAILED``."""

    version: str = ""
    """The cluster's Kubernetes version, e.g. ``1.33``."""

    platform_version: str = ""
    """The provider's version of the control plane, e.g. ``eks.9``."""

    issues: tuple[HealthIssue, ...] = ()
    """The control plane's health issues, or none."""

    nodegroups: list[NodeGroupHealth] = []
    """The cluster's node groups."""

    addons: list[AddonHealth] = []
    """The cluster's add-ons."""

    insights: list[ClusterInsight] = []
    """The provider's insights about the cluster."""

    errors: list[str] = []
    """The parts that could not be read, and why, e.g. ``insights: AccessDeniedException``."""


VERSION_NUMBERS = re.compile(r"\d+")
"""The numbers of a version string, wherever they are, e.g. 1, 19, 0 and 2 in ``v1.19.0-eksbuild.2``."""


def version_key(version: str) -> tuple[int, ...]:
    """
    Convert a version to a tuple of its numbers, so that versions can be compared in their numeric order.

    Compared as text, ``v1.9.0`` sorts after ``v1.19.0``. Compared as tuples, ``(1, 9, 0)`` sorts before ``(1, 19, 0)``.

    :param version: The version, e.g. ``v1.19.0-eksbuild.2``.
    :returns: Its numbers, in order, e.g. ``(1, 19, 0, 2)``, or an empty tuple if it contains none.
    """
    numbers = VERSION_NUMBERS.findall(version)
    return tuple(int(number) for number in numbers)


__all__ = [
    "AddonHealth",
    "ClusterHealth",
    "ClusterInsight",
    "HealthIssue",
    "NodeGroupHealth",
    "version_key",
]
