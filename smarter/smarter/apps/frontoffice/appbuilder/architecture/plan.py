"""
Build the tree of an app's resources from its manifests.

A manifest refers to the resources that it uses by name, as an LLMClient refers to its plugins. :data:`REFERENCES`
holds the fields of each kind that do so, which smarter-types defines. The root of the tree is the app, and its
children are the resources that no other resource of the app refers to.

The tree is derived from the manifests alone, without consulting the platform, so the same manifests always produce the
same tree.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Optional

from pydantic import JsonValue

from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.appbuilder.manifests import (
    ManifestIdentity,
    ManifestRefusedError,
    parse,
)
from smarter.lib.typing import SmarterDictType

APP_KIND = "App"
"""The pseudo-kind of the root node, which represents the app.

It is not a SAM kind.
"""

EXTENSION_KIND = "Extension"
"""The pseudo-kind of a Smarter Extension, which is not a SAM kind either."""

DNS_KIND = "DNS record"
TLS_KIND = "TLS certificate"
INGRESS_KIND = "Kubernetes ingress"

DEPLOYMENT_KINDS = (DNS_KIND, TLS_KIND, INGRESS_KIND)
"""The infrastructure that Smarter creates to serve a deployed LLMClient on its own hostname."""

MARIADB_KIND = "MariaDB database"
"""The infrastructure that stores the data of a Database."""

S3_KIND = "S3 folder"
"""The infrastructure that stores the files of a FileStore."""

STORAGE_KINDS = {SAMKinds.DATABASE.value: MARIADB_KIND, SAMKinds.FILE_STORE.value: S3_KIND}
"""The storage infrastructure that Smarter creates for each kind that holds an app's own data."""

MAXIMUM_NODES = 500
"""The number of declared resources after which the tree is no longer expanded.

A resource appears once beneath each resource that uses it, so a small number of manifests can produce a very large
tree. Beyond this limit, resources are added as leaves.
"""

CUSTOM_DOMAIN = (SAMKinds.CUSTOM_DOMAIN.value,)
PLUGINS = tuple(kind.value for kind in SAMKinds.all_plugins())

PEOPLE = (SAMKinds.ACCOUNT, SAMKinds.USER)
"""The kinds that say whose a resource is, or who may use it, and so are not part of what an app is built from."""


def architecture_references() -> dict[str, dict[str, tuple[str, ...]]]:
    """
    Return the references that make up an app's tree, out of those that smarter-types defines for every kind.

    ``SAMKinds.references`` is the definition of which fields of a kind name other resources. The tree leaves out:

    - a Budget's, because a budget limits the resources that it names, and does not use them,
    - the references to an Account or a User (:data:`PEOPLE`).

    It adds an LLMClient's ``extensions``, which name Smarter Extensions. Those are not SAM resources.

    :returns: Each kind's fields, by path, and the kinds that each field may refer to.
    """
    references: dict[str, dict[str, tuple[str, ...]]] = {}
    for kind in SAMKinds:
        if kind == SAMKinds.BUDGET:
            continue
        fields: dict[str, tuple[str, ...]] = {}
        for path, named_kinds in kind.references.items():
            if named_kinds[0] not in PEOPLE:
                fields[path] = tuple(named_kind.value for named_kind in named_kinds)
        references[kind.value] = fields
    references[SAMKinds.LLM_CLIENT.value]["extensions"] = (EXTENSION_KIND,)
    return references


REFERENCES = architecture_references()
"""The fields of each kind's ``spec`` that refer to other resources, and the kinds that each field may refer to.

A path traverses lists implicitly: ``config.harnesses.llmClientName`` is that field of every item in
``config.harnesses``.
"""


@dataclass(frozen=True)
class Reference:
    """A reference from a manifest to another resource: its name, and the kinds that the field may refer to."""

    kinds: tuple[str, ...]
    name: str


@dataclass(frozen=True)
class PlannedManifest:
    """The properties of a manifest that are needed to build the tree."""

    path: str
    identity: ManifestIdentity
    references: tuple[Reference, ...] = ()
    is_deployed: bool = False
    """Whether the manifest is that of an LLMClient that is to be deployed."""

    domain_name: str = ""
    """The domain name that a CustomDomain manifest declares, or an empty string for any other kind.

    LLMClients refer to a CustomDomain by its domain name rather than by its resource name.
    """


@dataclass
class PlanNode:
    """A node of the resource tree."""

    kinds: tuple[str, ...]
    """The resource's kind or, if the app does not declare the resource, every kind that it may be."""

    name: str
    """The resource's name, or an empty string for infrastructure that Smarter creates, such as a DNS record."""

    path: str = ""
    """The path of the resource's manifest, or an empty string if the app does not declare the resource."""

    children: list["PlanNode"] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """
        The kind to display.

        For a plugin that the app does not declare, whose exact kind is therefore unknown, it is the generic ``Plugin``.
        """
        if self.kinds == PLUGINS:
            return SAMKinds.STATIC_PLUGIN.value
        return self.kinds[0]


def values_at(value: Optional[JsonValue], keys: list[str]) -> Iterator[str]:
    """
    Yield the resource names at a given path within a manifest's ``spec``.

    :param value: The ``spec``, or a part of it.
    :param keys: The remaining keys of the path, relative to ``value``.
    :yields: The names. Empty strings, and values that are not strings, are ignored.
    """
    if isinstance(value, list):
        for item in value:
            yield from values_at(item, keys)
    elif keys and isinstance(value, dict):
        yield from values_at(value.get(keys[0]), keys[1:])
    elif not keys and isinstance(value, str) and value:
        yield value


def references_of(kind: str, spec: JsonValue) -> tuple[Reference, ...]:
    """
    Return the distinct resources that a manifest refers to.

    :param kind: The manifest's kind.
    :param spec: The manifest's ``spec``.
    :returns: The references, without duplicates, in the order of :data:`REFERENCES`.
    """
    # a dict removes duplicates and, unlike a set, preserves insertion order.
    found: dict[Reference, None] = {}
    for path, kinds in REFERENCES.get(kind, {}).items():
        for name in values_at(spec, path.split(".")):
            found[Reference(kinds=kinds, name=name)] = None
    return tuple(found)


def says_deployed(kind: str, spec: JsonValue) -> bool:
    """
    Return whether a manifest declares an LLMClient that is to be deployed.

    :param kind: The manifest's kind.
    :param spec: The manifest's ``spec``.
    :returns: True if the kind is ``LLMClient`` and ``spec.config.prompt.deployed`` is true.
    """
    value = spec
    for key in ("config", "prompt", "deployed"):
        if not isinstance(value, dict):
            return False
        value = value.get(key)
    return kind == SAMKinds.LLM_CLIENT.value and value is True


def planned_manifest(path: str, identity: ManifestIdentity, content: str) -> PlannedManifest:
    """
    Parse a manifest, and extract the properties that are needed to build the tree.

    :param path: The manifest's path in the app's repository.
    :param identity: The manifest's kind and name, as recorded in the project.
    :param content: The manifest's YAML.
    :returns: The parsed manifest. If the YAML is invalid, for example because the user is still editing the file, the
        result has no references.
    """
    try:
        manifest: SmarterDictType = parse(content)
    except ManifestRefusedError:
        return PlannedManifest(path=path, identity=identity)
    spec = manifest.get("spec")
    domain_names = []
    if identity.kind == SAMKinds.CUSTOM_DOMAIN.value:
        domain_names = list(values_at(spec, ["config", "domainName"]))
    return PlannedManifest(
        path=path,
        identity=identity,
        references=references_of(identity.kind, spec),
        is_deployed=says_deployed(identity.kind, spec),
        domain_name=domain_names[0] if domain_names else "",
    )


class AppPlan:
    """Builds an app's resource tree from its manifests."""

    def __init__(self, name: str, manifests: Iterable[PlannedManifest]):
        """
        Index the manifests by identity and by domain name.

        :param name: The app's name.
        :param manifests: The app's manifests.
        """
        self.name = name
        self.manifests = {manifest.identity: manifest for manifest in manifests}
        self.by_domain = {
            manifest.domain_name: manifest for manifest in self.manifests.values() if manifest.domain_name
        }
        self.count = 0

    def declared(self, reference: Reference) -> Optional[PlannedManifest]:
        """
        Resolve a reference to a manifest of the app.

        :param reference: The reference to resolve.
        :returns: The manifest that declares the resource, or None if the app does not declare it.
        """
        for kind in reference.kinds:
            manifest = self.manifests.get(ManifestIdentity(kind=kind, name=reference.name))
            if manifest is not None:
                return manifest
        if reference.kinds == CUSTOM_DOMAIN:
            return self.by_domain.get(reference.name)
        return None

    def node(self, manifest: PlannedManifest, ancestors: frozenset[ManifestIdentity] = frozenset()) -> PlanNode:
        """
        Build the subtree of a declared resource.

        :param manifest: The resource's manifest.
        :param ancestors: The identities of the resource's ancestors in the tree. A resource that is among its own
            ancestors becomes a leaf, so that circular references, such as two LLMClients that call each other,
            terminate.
        :returns: The resource's node, with its descendants.
        """
        identity = manifest.identity
        node = PlanNode(kinds=(identity.kind,), name=identity.name, path=manifest.path)
        self.count += 1
        if identity in ancestors or self.count > MAXIMUM_NODES:
            return node
        above = ancestors | {identity}
        for reference in manifest.references:
            used = self.declared(reference)
            if used is None:
                node.children.append(PlanNode(kinds=reference.kinds, name=reference.name))
            else:
                node.children.append(self.node(used, above))
        if manifest.is_deployed:
            node.children.extend(PlanNode(kinds=(kind,), name="") for kind in DEPLOYMENT_KINDS)
        storage = STORAGE_KINDS.get(identity.kind)
        if storage is not None:
            node.children.append(PlanNode(kinds=(storage,), name=""))
        return node

    def top_manifests(self) -> list[PlannedManifest]:
        """
        Return the manifests of the resources directly beneath the root.

        :returns: The manifests that no other manifest refers to, sorted by path. If a group of resources is reachable
            only through a circular reference, the first of them by path is included, so that every manifest appears in
            the tree.
        """
        uses: dict[ManifestIdentity, list[PlannedManifest]] = {}
        named: set[ManifestIdentity] = set()
        for manifest in self.manifests.values():
            used = [self.declared(reference) for reference in manifest.references]
            uses[manifest.identity] = [other for other in used if other is not None and other != manifest]
            named.update(other.identity for other in uses[manifest.identity])
        in_order = sorted(self.manifests.values(), key=lambda manifest: manifest.path)
        unnamed = [manifest for manifest in in_order if manifest.identity not in named]
        reached: set[ManifestIdentity] = set()
        top = []
        for manifest in [*unnamed, *in_order]:
            if manifest.identity in reached:
                continue
            top.append(manifest)
            waiting = [manifest]
            while waiting:
                current = waiting.pop()
                if current.identity not in reached:
                    reached.add(current.identity)
                    waiting.extend(uses[current.identity])
        return top

    def tree(self) -> PlanNode:
        """
        Build the app's resource tree.

        :returns: The root node, which represents the app.
        """
        children = [self.node(manifest) for manifest in self.top_manifests()]
        return PlanNode(kinds=(APP_KIND,), name=self.name, children=children)


__all__ = [
    "APP_KIND",
    "DEPLOYMENT_KINDS",
    "DNS_KIND",
    "EXTENSION_KIND",
    "INGRESS_KIND",
    "MARIADB_KIND",
    "MAXIMUM_NODES",
    "PEOPLE",
    "PLUGINS",
    "REFERENCES",
    "S3_KIND",
    "STORAGE_KINDS",
    "TLS_KIND",
    "AppPlan",
    "PlanNode",
    "PlannedManifest",
    "Reference",
    "architecture_references",
    "planned_manifest",
    "references_of",
    "says_deployed",
    "values_at",
]
