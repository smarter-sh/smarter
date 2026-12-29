"""
Manages the compute of LLMHosts, i.e. the nodes that they run on.

Each :class:`~smarter.apps.backoffice.llmhost.models.LLMHostCompute` is one node group, whose nodes Smarter adds and
removes itself: it does not assume that the cluster has an autoscaler that knows about GPU instance types.

- :func:`pod_requests` and :func:`fits` compare an LLMHost's pod to a compute's node.
- :func:`choose_compute` chooses the cheapest compute that an LLMHost's pod fits.
- :func:`nodes_needed` packs the pods of a compute's LLMHosts onto its nodes.
- :func:`cost_per_hour` is one replica's share of its node's price.
- :class:`ComputeProvisioner` reconciles a compute's node group with its LLMHosts: it creates the node group, adds nodes
  when LLMHosts need them, and removes empty nodes that they no longer do.
- :func:`builtin_computes` are the LLMHostComputes of the Smarter admin, which every account may use: those that
  ``manage.py initialize_platform`` applies from https://github.com/smarter-sh/example-manifests.

A node group has as many nodes as its LLMHosts' pods need, which is usually one per pod: an LLMHost runs on a node of
its own unless its compute's node has room for several of its pods.
"""

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Optional

from django.db.models import QuerySet
from django.utils import timezone

from smarter.apps.backoffice.llmhost.const import (
    DEFAULT_CPU,
    DEFAULT_MEMORY,
    LABEL_COMPUTE,
)
from smarter.apps.backoffice.llmhost.manifest.enum import SAMLLMHostStatusEnum
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.spec import SAMLLMHostSpec
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute
from smarter.apps.backoffice.llmhost.models.compute import (
    LLMHostComputeNodeGroupStatus,
)
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .cluster import ClusterBackend, get_cluster
from .exceptions import LLMHostComputeError
from .nodegroups import NodeGroupBackend, get_nodegroups

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING])

NodeGroupStatus = LLMHostComputeNodeGroupStatus

QUANTITY_SUFFIXES = {
    "": 1,
    "k": 10**3,
    "M": 10**6,
    "G": 10**9,
    "T": 10**12,
    "P": 10**15,
    "E": 10**18,
    "Ki": 2**10,
    "Mi": 2**20,
    "Gi": 2**30,
    "Ti": 2**40,
    "Pi": 2**50,
    "Ei": 2**60,
}
"""The suffixes of a Kubernetes memory quantity, and the number of bytes that each stands for."""


def cpu_millicores(value: Optional[str]) -> int:
    """
    Convert a Kubernetes CPU quantity into millicores.

    .. code-block:: python

        cpu_millicores("4")  # 4000
        cpu_millicores("3500m")  # 3500

    :param value: The quantity, or None for the default, :data:`~smarter.apps.backoffice.llmhost.const.DEFAULT_CPU`.
    :returns: The millicores, rounded up.
    """
    value = str(value or DEFAULT_CPU).strip()
    if value.endswith("m"):
        return math.ceil(float(value[:-1]))
    return math.ceil(float(value) * 1000)


def memory_mib(value: Optional[str]) -> int:
    """
    Convert a Kubernetes memory quantity into MiB.

    .. code-block:: python

        memory_mib("24Gi")  # 24576

    :param value: The quantity, or None for the default, :data:`~smarter.apps.backoffice.llmhost.const.DEFAULT_MEMORY`.
    :returns: The MiB, rounded up.
    :raises LLMHostComputeError: If it is not a memory quantity.
    """
    match = re.match(r"^([0-9.]+)([a-zA-Z]*)$", str(value or DEFAULT_MEMORY).strip())
    if not match or match.group(2) not in QUANTITY_SUFFIXES:
        raise LLMHostComputeError(f"'{value}' is not a Kubernetes memory quantity, e.g. 24Gi.")
    return math.ceil(float(match.group(1)) * QUANTITY_SUFFIXES[match.group(2)] / 2**20)


@dataclass(frozen=True)
class PodRequests:
    """
    What one replica of an LLMHost requests of its node.

    :ivar cpu_millicores: The CPU, in millicores.
    :ivar memory_mib: The memory, in MiB.
    :ivar gpus: The number of GPUs.
    :ivar vram_gb: The GPU memory that the model requires, on all of its GPUs together, or 0 if the spec doesn't say.
    """

    cpu_millicores: int
    memory_mib: int
    gpus: int = 0
    vram_gb: int = 0


def pod_requests(spec: SAMLLMHostSpec) -> PodRequests:
    """
    Return what one replica of an LLMHost requests, as the renderer requests it.

    :param spec: The LLMHost's spec.
    :returns: The requests, with the defaults for the CPU and memory that the spec leaves out.
    """
    resources = spec.resources
    return PodRequests(
        cpu_millicores=cpu_millicores(resources.cpu),
        memory_mib=memory_mib(resources.memory),
        gpus=resources.gpuCount,
        vram_gb=resources.vramRequiredGb or 0,
    )


def fits(pod: PodRequests, compute: LLMHostCompute) -> list[str]:
    """
    Return the reasons why a pod does not fit one of the compute's nodes.

    :param pod: The pod's requests, from :func:`pod_requests`.
    :param compute: The compute.
    :returns: The reasons, for people. Empty if the pod fits.
    """
    reasons = []
    if pod.gpus > compute.gpu_count:
        reasons.append(f"it requests {pod.gpus} GPUs, and the node has {compute.gpu_count}")
    elif pod.gpus and pod.vram_gb > pod.gpus * compute.gpu_memory_gb:
        reasons.append(
            f"it requires {pod.vram_gb} GB of GPU memory, and {pod.gpus} of the node's GPUs have "
            f"{pod.gpus * compute.gpu_memory_gb} GB"
        )
    if pod.cpu_millicores > compute.allocatable_cpu_millicores:
        reasons.append(
            f"it requests {pod.cpu_millicores}m CPU, and the node can allocate about "
            f"{compute.allocatable_cpu_millicores}m"
        )
    if pod.memory_mib > compute.allocatable_memory_mib:
        reasons.append(
            f"it requests {pod.memory_mib}Mi memory, and the node can allocate about "
            f"{compute.allocatable_memory_mib}Mi"
        )
    return reasons


def cost_per_hour(pod: PodRequests, compute: Optional[LLMHostCompute]) -> Optional[Decimal]:
    """
    Return one replica's share of its node's price.

    It is the largest of its shares of the node's GPUs, CPU and memory, since that is what keeps the rest of the node
    from other pods.

    :param pod: The replica's pod requests.
    :param compute: The LLMHostCompute whose node runs the pod, or None.
    :returns: The price per hour, at most the node's, or None if there is no compute, or it has no price.
    """
    if compute is None or compute.price_per_hour is None:
        return None
    shares = [
        Decimal(pod.cpu_millicores) / Decimal(compute.allocatable_cpu_millicores),
        Decimal(pod.memory_mib) / Decimal(compute.allocatable_memory_mib),
    ]
    if compute.gpu_count:
        shares.append(Decimal(pod.gpus) / Decimal(compute.gpu_count))
    largest_share = max(shares)
    share = min(largest_share, Decimal(1))
    cost = share * compute.price_per_hour
    return cost.quantize(Decimal("0.0001"))


def choose_compute(pod: PodRequests, computes: Iterable[LLMHostCompute]) -> LLMHostCompute:
    """
    Return the compute with the cheapest node that a pod fits.

    It compares the node's price, not the pod's share of it: an LLMHost usually has a node to itself, so a larger node
    costs more even though a small pod's share of it is less. A pod that requests no GPUs is placed on a CPU node, if
    one fits it. A compute without a price is chosen last.

    :param pod: The pod's requests, from :func:`pod_requests`.
    :param computes: The computes to choose from.
    :returns: The compute.
    :raises LLMHostComputeError: If the pod fits none.
    """
    candidates = [compute for compute in computes if not fits(pod, compute)]
    if not pod.gpus and any(not compute.has_gpu for compute in candidates):
        candidates = [compute for compute in candidates if not compute.has_gpu]
    if not candidates:
        raise LLMHostComputeError(
            "No LLMHostCompute fits the LLMHost's resources. Reduce spec.resources, or apply an "
            "LLMHostCompute manifest whose node is large enough."
        )

    def price(compute: LLMHostCompute):
        """
        Return the sort key of a compute: the cheapest first, those of unknown price last, then by name.

        :param compute: The compute.
        :returns: The key.
        """
        return (compute.price_per_hour is None, compute.price_per_hour or Decimal(0), compute.name)

    return min(candidates, key=price)


def computes_for(user_profile: UserProfile) -> QuerySet:
    """
    Return the LLMHostComputes that a user's LLMHosts may run on: those that the user may read.

    :param user_profile: The user's profile.
    :returns: The LLMHostComputes.
    """
    return LLMHostCompute.objects.with_read_permission_for(user_profile.user)  # type: ignore[attr-defined]


def builtin_computes() -> QuerySet:
    """
    Return the built-in LLMHostComputes: those that the Smarter admin owns, which every account may use.

    :returns: The LLMHostComputes.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.caching import smarter_cached_objects

    return LLMHostCompute.objects.filter(user_profile=smarter_cached_objects.smarter_admin_user_profile)


def resolve_compute(spec: SAMLLMHostSpec, user_profile: UserProfile) -> LLMHostCompute:
    """
    Return the compute that an LLMHost runs on.

    It is the one that ``spec.compute`` names, else the one that :func:`choose_compute` chooses, of those that the
    LLMHost's owner may read. If several have the name, the owner's own is preferred, then their account's, then the
    Smarter admin's, i.e. the built-in one.

    :param spec: The LLMHost's spec.
    :param user_profile: The LLMHost's owner.
    :returns: The compute.
    :raises LLMHostComputeError: If ``spec.compute`` does not exist, or the LLMHost's pod does not fit it, or fits none.
    """
    pod = pod_requests(spec)
    computes = computes_for(user_profile)
    if not spec.compute:
        return choose_compute(pod, computes)
    matches = list(computes.filter(name=spec.compute).select_related("user_profile"))
    if not matches:
        names = sorted(set(computes.values_list("name", flat=True)))
        raise LLMHostComputeError(f"compute: {spec.compute} does not exist. Choose one of: {names}.")

    def precedence(compute: LLMHostCompute) -> int:
        """
        Return the sort key of a compute: the user's own first, then their account's, then any other.

        :param compute: The compute.
        :returns: 0, 1 or 2.
        """
        if compute.user_profile_id == user_profile.pk:  # type: ignore[attr-defined]
            return 0
        return 1 if compute.user_profile.account_id == user_profile.account_id else 2  # type: ignore[attr-defined]

    compute = min(matches, key=precedence)
    reasons = fits(pod, compute)
    if reasons:
        raise LLMHostComputeError(f"compute: the LLMHost does not fit a {compute.name} node: {'; '.join(reasons)}.")
    return compute


def nodes_needed(pods: Iterable[PodRequests], compute: LLMHostCompute) -> int:
    """
    Return the number of the compute's nodes that the pods need.

    It places the largest pod first, each on the first node that has room for it, by the node's estimated allocatable
    capacity. The scheduler places pods in much the same way.

    :param pods: The pods' requests.
    :param compute: The compute.
    :returns: The number of nodes.
    """
    nodes: list[list[int]] = []
    capacity = [compute.gpu_count, compute.allocatable_cpu_millicores, compute.allocatable_memory_mib]
    for pod in sorted(pods, key=lambda p: (p.gpus, p.memory_mib, p.cpu_millicores), reverse=True):
        need = [pod.gpus, pod.cpu_millicores, pod.memory_mib]
        for free in nodes:
            if all(n <= f for n, f in zip(need, free)):
                for i, n in enumerate(need):
                    free[i] -= n
                break
        else:
            nodes.append([c - n for c, n in zip(capacity, need)])
    return len(nodes)


def node_ready(node: SmarterDictType) -> bool:
    """
    Return whether a Node's Ready condition is True.

    :param node: The Node, as a Kubernetes API dict.
    :returns: True if it is ready, False if it is not, or reports no Ready condition.
    """
    status = node.get("status", {})
    conditions = status.get("conditions", []) or []
    for condition in conditions:
        if condition.get("type") == "Ready":
            return condition.get("status") == "True"
    return False


@dataclass
class ComputeState:
    """
    A compute's node group, compared with what its LLMHosts need.

    :ivar compute: The compute's name.
    :ivar nodegroup_status: The node group's status, a
        :class:`~smarter.apps.backoffice.llmhost.models.compute.LLMHostComputeNodeGroupStatus` value.
    :ivar needed: The number of nodes that the LLMHosts need.
    :ivar desired: The node group's desired size.
    :ivar ready: The number of its nodes that are ready.
    :ivar nodes: The number of its nodes that have joined the cluster.
    :ivar message: The state, for people.
    :ivar actions: What the reconcile changed, for people.
    """

    compute: str
    nodegroup_status: str
    needed: int
    desired: int
    ready: int
    nodes: int
    message: str
    actions: list[str] = field(default_factory=list)

    @property
    def provisioning(self) -> bool:
        """Return whether nodes are on their way: the node group is being created, or has nodes that are not ready."""
        if self.nodegroup_status in (NodeGroupStatus.CREATING, NodeGroupStatus.UPDATING):
            return True
        return self.ready < min(self.desired, self.needed)

    @property
    def settled(self) -> bool:
        """Return whether the node group has the nodes that its LLMHosts need, and no more."""
        return (
            self.nodegroup_status in (NodeGroupStatus.ACTIVE, NodeGroupStatus.ABSENT)
            and self.desired == self.ready == self.nodes
            and self.desired >= self.needed
            and not self.actions
        )


class ComputeProvisioner:
    """
    Reconciles a compute's node group with the LLMHosts that run on it.

    :param cluster: The Kubernetes cluster, whose Nodes and pods it reads.
    :param nodegroups: The cloud's node groups.
    """

    def __init__(self, cluster: Optional[ClusterBackend] = None, nodegroups: Optional[NodeGroupBackend] = None):
        self._cluster = cluster
        self._nodegroups = nodegroups

    @property
    def cluster(self) -> ClusterBackend:
        """
        Return the Kubernetes cluster.

        :returns: The one given, else that of :func:`~smarter.apps.backoffice.llmhost.services.cluster.get_cluster`.
        """
        if self._cluster is None:
            self._cluster = get_cluster()
        return self._cluster

    @property
    def nodegroups(self) -> NodeGroupBackend:
        """
        Return the cloud's node groups.

        :returns: The one given, else that of
            :func:`~smarter.apps.backoffice.llmhost.services.nodegroups.get_nodegroups`.
        """
        if self._nodegroups is None:
            self._nodegroups = get_nodegroups()
        return self._nodegroups

    @staticmethod
    def demand(compute: LLMHostCompute) -> list[PodRequests]:
        """
        Return the pods of the compute's deployed LLMHosts: one per replica.

        It reads the database, not the cluster, so that an LLMHost being launched counts before its pods exist. An
        LLMHost whose spec is invalid is skipped.

        :param compute: The compute.
        :returns: The pods' requests.
        """
        pods: list[PodRequests] = []
        llmhosts = LLMHost.objects.filter(compute=compute, status__in=SAMLLMHostStatusEnum.deployed())
        for llmhost in llmhosts:
            try:
                spec = SAMLLMHostSpec(**(llmhost.spec or {}))
            except Exception as e:  # pylint: disable=broad-except
                logger.warning(
                    "skipped %s, whose spec is invalid: %s",
                    llmhost,
                    e,
                )
                continue
            pods.extend([pod_requests(spec)] * spec.scaling.replicas)
        return pods

    def nodes(self, compute: LLMHostCompute) -> list[SmarterDictType]:
        """
        Return the compute's Kubernetes Nodes.

        :param compute: The compute.
        :returns: The Nodes, as Kubernetes API dicts.
        """
        return self.cluster.list_resources("nodes", f"{LABEL_COMPUTE}={compute.name}")

    def busy_nodes(self, compute: LLMHostCompute) -> set[str]:
        """
        Return the compute's nodes on which LLMHost pods are scheduled.

        :param compute: The compute.
        :returns: The nodes' names.
        """
        pods = self.cluster.list_resources("pods", f"{LABEL_COMPUTE}={compute.name}")
        return {pod.get("spec", {}).get("nodeName") for pod in pods if pod.get("spec", {}).get("nodeName")}

    def reconcile(self, compute: LLMHostCompute) -> ComputeState:
        """
        Give the compute's node group the nodes that its LLMHosts need.

        - It creates the node group, if LLMHosts need nodes and it does not exist.
        - It raises the desired size, up to the compute's max_nodes, if they need more nodes.
        - It removes nodes on which no LLMHost pod is scheduled, if they need fewer. Nodes that have not joined the
          cluster yet are not removed: a later reconcile removes them, if they are still not needed.

        It is idempotent, and does not wait: a node takes minutes to start, so the ``reconcile_llmhost_compute`` task
        reconciles again until the node group is settled.

        :param compute: The compute, on which the state is saved.
        :returns: The state of the node group, and what was changed.
        :raises LLMHostComputeError: If the cloud is unavailable, or rejects a change.
        """
        if not self.nodegroups.ready:
            raise LLMHostComputeError("The cloud's node groups cannot be managed: AWS is not configured.")
        needed = nodes_needed(self.demand(compute), compute)
        nodegroup = self.nodegroups.describe(compute)
        nodes = self.nodes(compute)
        ready_nodes = [node for node in nodes if node_ready(node)]
        actions: list[str] = []
        status = nodegroup.status if nodegroup else NodeGroupStatus.ABSENT
        desired = nodegroup.desired if nodegroup else 0
        target = min(needed, compute.max_nodes)
        message = ""

        if nodegroup is None:
            if target:
                nodegroup = self.nodegroups.create(compute, target)
                status, desired = nodegroup.status, nodegroup.desired
                actions.append(f"created node group {compute.nodegroup_name} with {target} nodes")
        elif status in NodeGroupStatus.failed():
            message = (
                f"Node group {nodegroup.name} is {status}: {'; '.join(nodegroup.issues) or 'see the AWS console'}."
            )
        elif status != NodeGroupStatus.ACTIVE:
            message = f"Node group {nodegroup.name} is {status}."
        elif target > desired:
            self.nodegroups.scale(compute, target)
            actions.append(f"scaled node group {nodegroup.name} from {desired} to {target} nodes")
            desired = target
        elif target < desired:
            desired = self._remove_idle_nodes(compute, ready_nodes, desired, target, actions)

        if not message:
            message = self._progress_message(compute, needed, desired, target, len(ready_nodes))
        state = ComputeState(
            compute=compute.name,
            nodegroup_status=status,
            needed=needed,
            desired=desired,
            ready=len(ready_nodes),
            nodes=len(nodes),
            message=message,
            actions=actions,
        )
        self._persist(compute, state)
        for action in actions:
            logger.info("%s: %s", compute, action)
        return state

    def _remove_idle_nodes(
        self,
        compute: LLMHostCompute,
        ready_nodes: list[SmarterDictType],
        desired: int,
        target: int,
        actions: list[str],
    ) -> int:
        """
        Remove ready nodes on which no LLMHost pod is scheduled, until the node group is down to ``target``.

        :param compute: The compute whose node group shrinks.
        :param ready_nodes: The compute's nodes that are ready.
        :param desired: The node group's desired size.
        :param target: The size that the compute's LLMHosts need, capped at its maximum.
        :param actions: The reconcile's list of actions, to which each removal is appended.
        :returns: The node group's desired size after the removals.
        """
        busy = self.busy_nodes(compute)
        idle = [node for node in ready_nodes if node["metadata"]["name"] not in busy]
        # the first (desired - target) idle nodes: as many as the node group has too many, or
        # fewer, if fewer of them are idle.
        for node in idle[: desired - target]:
            provider_id = node.get("spec", {}).get("providerID", "")
            self.nodegroups.remove_node(compute, provider_id)
            actions.append(f"removed idle node {node['metadata']['name']}")
            desired -= 1
        return desired

    @staticmethod
    def _progress_message(compute: LLMHostCompute, needed: int, desired: int, target: int, ready: int) -> str:
        """
        Describe how far the compute's node group is from what its LLMHosts need.

        :param compute: The compute.
        :param needed: The number of nodes that its LLMHosts need.
        :param desired: The node group's desired size.
        :param target: ``needed``, capped at the compute's maximum.
        :param ready: The number of its nodes that are ready.
        :returns: The compute's status message.
        """
        if needed > compute.max_nodes:
            message = (
                f"Its LLMHosts need {needed} nodes, more than its maximum of {compute.max_nodes}. "
                "Raise max_nodes, or destroy an LLMHost."
            )
        elif ready < min(desired, target):
            message = f"Waiting for {min(desired, target) - ready} {compute.instance_type} nodes to join the cluster."
        else:
            message = f"{ready} of {desired} nodes ready, for {needed} needed."
        return message

    @staticmethod
    def _persist(compute: LLMHostCompute, state: ComputeState) -> None:
        """
        Save the state of a node group on its compute.

        :param compute: The compute.
        :param state: The state, as of now.
        """
        compute.nodegroup_status = state.nodegroup_status
        compute.desired_nodes = state.desired
        compute.ready_nodes = state.ready
        compute.status_message = state.message
        compute.last_reconciled_at = timezone.now()
        compute.save(
            update_fields=[
                "nodegroup_status",
                "desired_nodes",
                "ready_nodes",
                "status_message",
                "last_reconciled_at",
                "updated_at",
            ]
        )

    def delete_nodegroup(self, compute: LLMHostCompute) -> None:
        """
        Delete the compute's node group.

        :param compute: The compute.
        :raises LLMHostComputeError: If LLMHosts still run on it, or the cloud refuses.
        """
        if compute.llmhosts.filter(status__in=SAMLLMHostStatusEnum.deployed()).exists():  # type: ignore[attr-defined]
            raise LLMHostComputeError(f"LLMHosts are deployed on {compute.name}. Destroy them first.")
        self.nodegroups.delete(compute.nodegroup_name)


__all__ = [
    "ComputeProvisioner",
    "ComputeState",
    "PodRequests",
    "choose_compute",
    "cost_per_hour",
    "cpu_millicores",
    "fits",
    "memory_mib",
    "nodes_needed",
    "builtin_computes",
    "computes_for",
    "pod_requests",
    "resolve_compute",
]
