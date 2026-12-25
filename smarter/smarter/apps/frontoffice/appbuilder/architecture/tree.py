"""
An app's architecture as the web console shows it: the plan of its manifests, with what the platform has of it now.

It is the tree of an LLMClient's Architecture tab (:mod:`smarter.apps.backoffice.console.dependency_tree`), for a whole app,
with a status for each resource. Beside them are the DNS records, the certificates and the ingresses of the LLMClients that
are deployed, and what holds the app's data. Their states are those that Smarter's own workers recorded, so showing the
tree asks neither the cluster nor the cloud.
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
"""
What the platform has of a node.

- ``planned``: nothing yet: its manifest was never applied.
- ``modified``: it was applied, and its manifest changed since.
- ``applied``: it is on the platform as its manifest says.
- ``leftover``: its manifest was deleted, and it is still on the platform.
- ``missing``: a manifest names it, or it was applied, and the platform has no such resource.
- ``pending``, ``ready``, ``failed`` and ``deleted``: how far what Smarter makes for a resource is, e.g. a DNS record.
"""

ICONS = {
    APP_KIND: "element-11",
    DNS_KIND: "route",
    TLS_KIND: "security-check",
    INGRESS_KIND: "entrance-left",
    MARIADB_KIND: "data",
    S3_KIND: "folder",
}
"""The icons of the kinds that aren't SAM's, as :func:`~smarter.apps.core.platform.sam.kinds.sam_kind_icon` names them."""


class AppArchitectureNode(AppBuilderModel):
    """A resource of the app, or something that Smarter makes for one, with what it uses."""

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
        Return a node of a resource's dependency tree.

        :param node: The node.
        :param status: The node's status. Those beneath it have none.
        :returns: The node, with those beneath it.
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
    """What an app is built from, and what it runs on."""

    tree: AppArchitectureNode = Field(..., description="The app, and beneath it its resources.")


DNS_STATUS: dict[Optional[str], ArchitectureStatus] = {
    LLMClient.DnsVerificationStatusChoices.VERIFIED.value: "ready",
    LLMClient.DnsVerificationStatusChoices.FAILED.value: "failed",
}
"""A DNS record's status, by what the deployment recorded.

Any other is ``pending``.
"""

TLS_STATUS: dict[Optional[str], ArchitectureStatus] = {
    LLMClient.TlsCertificateIssuanceStatusChoices.ISSUED.value: "ready",
    LLMClient.TlsCertificateIssuanceStatusChoices.FAILED.value: "failed",
}
"""A certificate's status, by what the deployment recorded.

Any other is ``pending``.
"""

STORAGE_STATUS: dict[str, ArchitectureStatus] = {
    Database.StatusChoices.PENDING.value: "pending",
    Database.StatusChoices.READY.value: "ready",
    Database.StatusChoices.FAILED.value: "failed",
    Database.StatusChoices.DELETED.value: "deleted",
}
"""The status of what holds an app's data, by the Database's or the FileStore's own."""


def made_node(kind: str, name: Optional[str], status: ArchitectureStatus) -> AppArchitectureNode:
    """
    Return the node of something that Smarter makes for a resource.

    :param kind: What it is, e.g. ``DNS record``.
    :param name: Its name, or None while it has none.
    :param status: Its status.
    :returns: The node.
    """
    return AppArchitectureNode(kind=kind, icon=ICONS[kind], name=name, status=status)


def deployment_nodes(llmclient: Optional[LLMClient]) -> list[AppArchitectureNode]:
    """
    Return what serves an LLMClient at an address of its own.

    :param llmclient: The LLMClient, or None if it isn't on the platform yet.
    :returns: Its DNS record, its certificate and its ingress.
    """
    if llmclient is None or not llmclient.deployed:
        return [made_node(kind, None, "planned") for kind in DEPLOYMENT_KINDS]
    certificate = llmclient.tls_certificate_issuance_status
    # the cluster requests the certificate for the ingress, so one that was requested says that there is an ingress.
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
    Return what holds the data of a Database or a FileStore.

    :param kind: What it is: :data:`~.plan.MARIADB_KIND` or :data:`~.plan.S3_KIND`.
    :param stored: The Database or the FileStore, or None if it isn't on the platform yet.
    :returns: The node, with how full it is.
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
    """Builds a project's tree, as its person sees it."""

    def __init__(self, project: AppProject):
        """
        Read the project's manifests.

        :param project: The project.
        """
        self.project = project
        self.person = project.user_profile
        self.dependencies = DependencyTree(self.person.user)
        self.files = {file.path: file for file in AppFile.objects.filter(project=project).exclude(kind="")}
        self.used: dict[tuple[tuple[str, ...], str], AppArchitectureNode] = {}

    def platform_resource(self, node: PlanNode) -> Optional[models.Model]:
        """
        Find a resource that the app uses without declaring it.

        :param node: Its node in the plan.
        :returns: The resource that applying the app would find, or None.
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
        Return the node of a resource that the app uses without declaring it, e.g. a Provider or a Secret.

        :param node: Its node in the plan.
        :returns: The node, with what the resource uses in turn, or a ``missing`` one if there is no such resource.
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
        Return the node of a resource that the app declares, without what it uses.

        :param file: Its manifest.
        :returns: The node, and the resource if the app applied it and it is on the platform.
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
        Return the node of a resource of the plan, with what it uses.

        :param plan: Its node in the plan.
        :returns: The node.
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
            # Smarter made its SqlConnection and its Secret, which no manifest names.
            made = self.dependencies.node(plan.kind, resource, readable=True)
            node.children.extend(AppArchitectureNode.from_dependency(child) for child in made.children)
        llmclient = resource if isinstance(resource, LLMClient) else None
        if is_deployed or (llmclient is not None and llmclient.deployed):
            node.children.extend(deployment_nodes(llmclient))
        return node

    def leftovers(self) -> list[AppArchitectureNode]:
        """
        Return the resources whose manifests were deleted, and that are still on the platform.

        :returns: Their nodes, by the manifests' paths.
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
        Return the app's architecture.

        :returns: The tree, whose root is the app.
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
