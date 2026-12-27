"""
The live architecture: how the web console shows which of an app's resources exist, and whether they work.

The diagram in the app's repository shows how the app is designed. A user who has applied the app also wants to know its
current state: whether each resource exists, whether the manifest has changed since, and whether the LLMClient's
hostname works yet. ``tree.py`` answers these questions with a tree that the web console displays in place of the
diagram.

**What it shows**

- **The status of each resource that the app declares**, such as ``applied`` or ``modified``. :data:`ArchitectureStatus`
  explains each status.
- **The resources that the app uses but does not declare**, such as a Provider, together with their own dependencies.
- **The infrastructure** that Smarter creates: the DNS record, TLS certificate and Kubernetes ingress of each deployed
  LLMClient, from :func:`deployment_nodes`, and the storage of each Database and FileStore, with its usage, from
  :func:`storage_node`.
- **Leftovers**: resources that still exist on the platform, although the user has deleted their manifests.

**How it works**

:meth:`ArchitectureTree.architecture` builds the tree in three steps:

1. It gets the design of the app from :mod:`~smarter.apps.frontoffice.appbuilder.architecture.plan`.
2. For each node of the design, it finds the resource on the platform, and determines the status.
3. It adds the leftovers.

For example, a user applies a clinic's LLMClient, and opens the page while Smarter deploys the LLMClient. The LLMClient
is ``applied``, and its DNS record is ``pending``. When Smarter has verified the DNS record, the status changes to
``ready``.

Smarter's workers record the status of the infrastructure in the database, and ``tree.py`` reads it there. Building the
tree therefore sends no request to the Kubernetes cluster or to the cloud provider. The dependencies of each resource
come from :mod:`smarter.apps.backoffice.console.dependency_tree`, which also serves the Architecture tab of an
LLMClient.
"""

from typing import Literal, Optional

from django.db import models
from pydantic import Field

from smarter.apps.backoffice.console.dependency_tree import (
    DependencyTree,
    SAMDependencyTreeNode,
)
from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.platform.sam.kinds import (
    kind_of_instance,
    sam_kind_icon,
)
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.manifests import (
    ManifestIdentity,
    own_resource,
    resources_in_reach,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .drawing import plan_of_project
from .plan import (
    APP_KIND,
    CUSTOM_DOMAIN,
    DEPLOYMENT_KINDS,
    DNS_KIND,
    EXTENSION_KIND,
    INGRESS_KIND,
    MARIADB_KIND,
    S3_KIND,
    TLS_KIND,
    PlanNode,
)

ArchitectureStatus = Literal[
    "planned", "modified", "applied", "leftover", "missing", "pending", "ready", "failed", "deleted"
]
"""The status of a node on the platform.

A resource that the app declares has one of these statuses:

- ``planned``: its manifest has never been applied.
- ``modified``: its manifest has changed since it was last applied.
- ``applied``: its manifest has not changed since it was last applied.
- ``leftover``: its manifest was deleted, but the resource still exists on the platform.
- ``missing``: its manifest was applied, but the resource no longer exists on the platform. A resource that the app uses
  without declaring it is also ``missing`` if it does not exist.

Infrastructure that Smarter creates, such as a DNS record, is ``planned`` until its resource exists, and then
``pending``, ``ready``, ``failed`` or ``deleted``.
"""

ICONS = {
    APP_KIND: "element-11",
    DNS_KIND: "route",
    TLS_KIND: "security-check",
    INGRESS_KIND: "entrance-left",
    MARIADB_KIND: "data",
    S3_KIND: "folder",
}
"""The icons of the node kinds that are not SAM kinds.

Each is a Keen Icons name, as returned by :func:`~smarter.apps.core.platform.sam.kinds.sam_kind_icon` for SAM kinds.
"""


class AppArchitectureNode(AppBuilderModel):
    """
    One card of the live architecture: a resource, or a piece of infrastructure, with those that it uses beneath it.

    The tree contains the resources that the app declares, the resources of others that they use, such as a Provider,
    and the infrastructure that Smarter creates for them, such as an LLMClient's DNS record or a Database's storage.

    **Fields**

    - ``kind`` and ``icon``: the SAM kind of a resource. The root is ``App``, and infrastructure has a descriptive kind,
      such as ``DNS record``.
    - ``name``: null for infrastructure that doesn't exist yet, and for a resource that the user may not read.
      ``readable`` is false in the second case.
    - ``status``: for a resource of the app, ``planned``, ``modified``, ``applied``, ``missing``, or ``leftover`` if its
      manifest was deleted and the resource remains. For infrastructure, ``planned``, ``pending``, ``ready``, ``failed``
      or ``deleted``. It is null for the app itself, and for a resource that the app only uses, unless that resource is
      ``missing``.
    - ``owner``, ``record_locator``, ``url`` and ``detail_url``: who owns the resource, and where to find it. They are
      null for infrastructure, and for a resource that doesn't exist yet.
    - ``used_bytes`` and ``limit_bytes``: the size and the limit of a Database's or a FileStore's storage. They are null
      for every other node, and until the storage is ready.
    - ``children``: what the resource uses. A resource that several others use appears beneath each of them.
    """

    kind: str = Field(..., description="The SAM kind, or App, Extension, or what Smarter makes, e.g. DNS record.")
    icon: str = Field(..., description="The kind's icon, a Keen Icons name without its ki- prefix.")
    name: Optional[str] = Field(..., description="Its name, or null if it has none, or the person may not read it.")
    owner: Optional[str] = Field(default=None, description="Who owns it, or null.")
    record_locator: Optional[str] = Field(default=None, description="Its record locator, or null before it is applied.")
    url: Optional[str] = Field(default=None, description="Its page in the web console, or null.")
    detail_url: Optional[str] = Field(default=None, description="The api of its detail, or null.")
    readable: bool = Field(default=True, description="Whether the person may read it.")
    status: Optional[ArchitectureStatus] = Field(
        default=None, description="What the platform has of it, or null for a resource that isn't the app's own."
    )
    used_bytes: Optional[int] = Field(
        default=None, description="How much the storage held when last measured, or null."
    )
    limit_bytes: Optional[int] = Field(default=None, description="How much it may hold, or null.")
    children: list["AppArchitectureNode"] = Field(default_factory=list, description="What it uses.")

    @classmethod
    def from_dependency(
        cls, node: SAMDependencyTreeNode, status: Optional[ArchitectureStatus] = None
    ) -> "AppArchitectureNode":
        """
        Convert a node of a resource's dependency tree, including its descendants.

        :param node: The node to convert.
        :param status: The status to assign to the node. Its descendants are assigned none.
        :returns: The converted node.
        """
        return cls(
            kind=node.kind,
            icon=node.icon,
            name=node.name,
            owner=node.owner,
            record_locator=node.recordLocator,
            url=node.url,
            detail_url=node.detailUrl,
            readable=node.readable,
            status=status,
            children=[cls.from_dependency(child) for child in node.children],
        )


class AppArchitecture(AppBuilderModel):
    """
    The live architecture of an app, which the web console displays in place of the diagram in the repository.

    ``tree`` is a node for the app itself. Its children are the resources that no other resource of the app uses, and
    the resources whose manifests were deleted but that are still on the platform. It has no children while the app has
    no manifests.

    The statuses are those at the time of the request. An ``AppEvent`` of the kind ``architecture`` tells the page to
    request the tree again.
    """

    tree: AppArchitectureNode = Field(..., description="The app, and beneath it its resources.")


DNS_STATUS: dict[Optional[str], ArchitectureStatus] = {
    LLMClient.DnsVerificationStatusChoices.VERIFIED.value: "ready",
    LLMClient.DnsVerificationStatusChoices.FAILED.value: "failed",
}
"""Maps an LLMClient's DNS verification status to the status of its DNS record's node.

Any status that is not listed maps to ``pending``.
"""

TLS_STATUS: dict[Optional[str], ArchitectureStatus] = {
    LLMClient.TlsCertificateIssuanceStatusChoices.ISSUED.value: "ready",
    LLMClient.TlsCertificateIssuanceStatusChoices.FAILED.value: "failed",
}
"""Maps an LLMClient's certificate issuance status to the status of its TLS certificate's node.

Any status that is not listed maps to ``pending``.
"""

STORAGE_STATUS: dict[str, ArchitectureStatus] = {
    Database.StatusChoices.PENDING.value: "pending",
    Database.StatusChoices.READY.value: "ready",
    Database.StatusChoices.FAILED.value: "failed",
    Database.StatusChoices.DELETED.value: "deleted",
}
"""Maps the status of a Database or FileStore to the status of its storage's node."""


def made_node(kind: str, name: Optional[str], status: ArchitectureStatus) -> AppArchitectureNode:
    """
    Create the node of an item of infrastructure that Smarter creates for a resource.

    :param kind: The kind of infrastructure, e.g. ``DNS record``.
    :param name: The name to display, or None if it has not been assigned one yet.
    :param status: The node's status.
    :returns: The node.
    """
    return AppArchitectureNode(kind=kind, icon=ICONS[kind], name=name, status=status)


def deployment_nodes(llmclient: Optional[LLMClient]) -> list[AppArchitectureNode]:
    """
    Create the nodes of the infrastructure that serves an LLMClient on its own hostname.

    :param llmclient: The LLMClient, or None if it does not exist on the platform yet.
    :returns: The nodes of its DNS record, TLS certificate and ingress. All are ``planned`` until the LLMClient is
        deployed.
    """
    if llmclient is None or not llmclient.deployed:
        return [made_node(kind, None, "planned") for kind in DEPLOYMENT_KINDS]
    certificate = llmclient.tls_certificate_issuance_status
    # the certificate is requested on behalf of the ingress, so a requested certificate implies that the ingress exists.
    has_ingress = certificate in (
        LLMClient.TlsCertificateIssuanceStatusChoices.REQUESTED.value,
        LLMClient.TlsCertificateIssuanceStatusChoices.ISSUED.value,
    )
    host = llmclient.hostname
    return [
        made_node(DNS_KIND, host, DNS_STATUS.get(llmclient.dns_verification_status, "pending")),
        made_node(TLS_KIND, host, TLS_STATUS.get(certificate, "pending")),
        made_node(INGRESS_KIND, host, "ready" if has_ingress else "pending"),
    ]


def storage_node(kind: str, stored: Optional[Database | FileStore]) -> AppArchitectureNode:
    """
    Create the node of the storage behind a Database or a FileStore.

    :param kind: The kind of storage: :data:`~.plan.MARIADB_KIND` or :data:`~.plan.S3_KIND`.
    :param stored: The Database or FileStore, or None if it does not exist on the platform yet.
    :returns: The node, which includes the storage's usage and limit once it is ready.
    """
    if stored is None:
        return made_node(kind, None, "planned")
    name = stored.database_name if isinstance(stored, Database) else stored.folder
    node = made_node(kind, name, STORAGE_STATUS[stored.status])
    if stored.is_ready:
        node.used_bytes = stored.size_bytes
        node.limit_bytes = stored.limit_bytes
    return node


class ArchitectureTree:
    """
    Builds the tree of one project's resources, with their current status.

    :meth:`architecture` returns the complete tree. It combines three kinds of nodes:

    - :meth:`own_node` creates the node of a resource that the app declares.
    - :meth:`used_node` creates the node of a resource that the app only uses, such as a Provider.
    - :meth:`leftovers` returns the nodes of the resources whose manifests were deleted.

    The tree respects the permissions of the project's owner: it hides the details of a resource that the owner may not
    read.
    """

    def __init__(self, project: AppProject):
        """
        Load the project's manifests.

        :param project: The project.
        """
        self.project = project
        self.person = project.user_profile
        self.dependencies = DependencyTree(self.person.user)
        self.files = {file.path: file for file in AppFile.objects.filter(project=project).exclude(kind="")}
        self.used: dict[tuple[tuple[str, ...], str], AppArchitectureNode] = {}

    def platform_resource(self, node: PlanNode) -> Optional[models.Model]:
        """
        Find a resource that the app uses but does not declare.

        :param node: The resource's node in the plan.
        :returns: The resource that the reference would resolve to if the app were applied, or None if there is none.
        """
        if node.kind == EXTENSION_KIND:
            return Extension.objects.filter(slug=node.name).first()
        for kind in node.kinds:
            for resource in resources_in_reach(self.person, ManifestIdentity(kind=kind, name=node.name)):
                if kind_of_instance(resource) in node.kinds:
                    return resource
        if node.kinds == CUSTOM_DOMAIN:
            domains = CustomDomain.objects.filter(domain_name=node.name)
            return domains.with_read_permission_for(self.person.user).first()
        return None

    def used_node(self, node: PlanNode) -> AppArchitectureNode:
        """
        Return the node of a resource that the app uses but does not declare, such as a Provider or a Secret.

        Nodes are cached, because several resources may use the same one.

        :param node: The resource's node in the plan.
        :returns: The node, with the resource's own dependencies. Its status is ``missing`` if the resource does not
            exist.
        """
        key = (node.kinds, node.name)
        found = self.used.get(key)
        if found is None:
            resource = self.platform_resource(node)
            if resource is None:
                icon = sam_kind_icon(node.kind)
                found = AppArchitectureNode(kind=node.kind, icon=icon, name=node.name, status="missing")
            else:
                kind = kind_of_instance(resource) or node.kind
                found = AppArchitectureNode.from_dependency(self.dependencies.node(kind, resource))
            self.used[key] = found
        return found

    def own_node(self, file: AppFile) -> tuple[AppArchitectureNode, Optional[models.Model]]:
        """
        Create the node of a resource that the app declares, without its dependencies.

        :param file: The resource's manifest.
        :returns: The node, and the resource itself, or None if the app has not applied it or it no longer exists.
        """
        resource = None
        if file.applied_digest:
            resource = own_resource(self.person, ManifestIdentity(kind=file.kind, name=file.name))
        status: ArchitectureStatus = "applied" if file.state == "applied" else "modified"
        if file.is_deleted:
            status = "leftover"
        if resource is None:
            status = "missing" if file.applied_digest else "planned"
            icon = sam_kind_icon(file.kind)
            return AppArchitectureNode(kind=file.kind, icon=icon, name=file.name, status=status), None
        dependency = self.dependencies.node(file.kind, resource, recursive=False, readable=True)
        return AppArchitectureNode.from_dependency(dependency, status), resource

    def node(self, plan: PlanNode) -> AppArchitectureNode:
        """
        Convert a node of the plan, including its descendants.

        :param plan: The node in the plan.
        :returns: The node, with the current status of the resource.
        """
        if not plan.path:
            return self.used_node(plan)
        node, resource = self.own_node(self.files[plan.path])
        is_deployed = False
        for child in plan.children:
            if child.kind in DEPLOYMENT_KINDS:
                is_deployed = True
            elif child.kind in (MARIADB_KIND, S3_KIND):
                stored = resource if isinstance(resource, (Database, FileStore)) else None
                node.children.append(storage_node(child.kind, stored))
            else:
                node.children.append(self.node(child))
        if isinstance(resource, Database):
            # Smarter creates the Database's SqlConnection and Secret, so no manifest of the app refers to them.
            made = self.dependencies.node(plan.kind, resource, readable=True)
            node.children.extend(AppArchitectureNode.from_dependency(child) for child in made.children)
        llmclient = resource if isinstance(resource, LLMClient) else None
        if is_deployed or (llmclient is not None and llmclient.deployed):
            node.children.extend(deployment_nodes(llmclient))
        return node

    def leftovers(self) -> list[AppArchitectureNode]:
        """
        Return the resources that still exist on the platform although their manifests were deleted.

        :returns: The nodes, sorted by the path of the deleted manifest.
        """
        nodes = []
        for path in sorted(self.files):
            file = self.files[path]
            if file.is_deleted and file.applied_digest:
                node, resource = self.own_node(file)
                if resource is not None:
                    nodes.append(node)
        return nodes

    def architecture(self) -> AppArchitecture:
        """
        Build the app's architecture.

        :returns: The architecture, whose tree has the app as its root.
        """
        plan = plan_of_project(self.project).tree()
        children = [self.node(child) for child in plan.children if not child.path or child.path in self.files]
        children.extend(self.leftovers())
        root = AppArchitectureNode(kind=APP_KIND, icon=ICONS[APP_KIND], name=plan.name, children=children)
        return AppArchitecture(tree=root)


__all__ = [
    "AppArchitecture",
    "AppArchitectureNode",
    "ArchitectureStatus",
    "ArchitectureTree",
    "deployment_nodes",
    "storage_node",
]
