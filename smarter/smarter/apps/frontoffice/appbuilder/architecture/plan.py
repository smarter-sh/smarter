"""
The tree of an app's resources, as its manifests describe it.

A manifest names the resources that it uses, e.g. an LLMClient its plugins, and :data:`REFERENCES` says in which fields. The
tree's root is the app, and beneath it are the resources that no other resource of the app names. The platform isn't asked,
so the tree is the same for everybody who has the manifests.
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
"""The kind of the tree's root, the app itself, which isn't a SAM kind."""

EXTENSION_KIND = "Extension"
"""The kind of an Extension, which isn't a SAM kind either."""

DNS_KIND = "DNS record"
TLS_KIND = "TLS certificate"
INGRESS_KIND = "Kubernetes ingress"

DEPLOYMENT_KINDS = (DNS_KIND, TLS_KIND, INGRESS_KIND)
"""What Smarter makes to serve a deployed LLMClient at an address of its own."""

MARIADB_KIND = "MariaDB database"
"""What a Database's data is in."""

S3_KIND = "S3 folder"
"""What a FileStore's files are in."""

STORAGE_KINDS = {SAMKinds.DATABASE.value: MARIADB_KIND, SAMKinds.FILE_STORE.value: S3_KIND}
"""What Smarter makes for each kind that holds an app's own data."""

MAXIMUM_NODES = 500
"""The most nodes of a tree.

A resource appears beneath each one that uses it, so a few manifests could make very many.
"""

SECRET = (SAMKinds.SECRET.value,)
PROVIDER = (SAMKinds.PROVIDER.value,)
LLM_CLIENT = (SAMKinds.LLM_CLIENT.value,)
GUARDRAIL = (SAMKinds.GUARDRAIL.value,)
CUSTOM_DOMAIN = (SAMKinds.CUSTOM_DOMAIN.value,)
API_CONNECTION = (SAMKinds.API_CONNECTION.value,)
PLUGINS = (
    SAMKinds.STATIC_PLUGIN.value,
    SAMKinds.API_PLUGIN.value,
    SAMKinds.SKILL_PLUGIN.value,
    SAMKinds.SQL_PLUGIN.value,
    SAMKinds.WEBSEARCH_PLUGIN.value,
    SAMKinds.IMAGE_SEARCH_PLUGIN.value,
    SAMKinds.FILE_LIBRARY_PLUGIN.value,
)
PLUGIN_REFERENCES: dict[str, tuple[str, ...]] = {"prompt.provider": PROVIDER}

REFERENCES: dict[str, dict[str, tuple[str, ...]]] = {
    SAMKinds.LLM_CLIENT.value: {
        "config.prompt.provider": PROVIDER,
        "config.experiment.variants.prompt.provider": PROVIDER,
        "config.media.images.provider": PROVIDER,
        "config.media.speech.provider": PROVIDER,
        "config.media.transcription.provider": PROVIDER,
        "config.prompt.customDomain.domain_name": CUSTOM_DOMAIN,
        "config.interview": (SAMKinds.INTERVIEW.value,),
        "config.agents.llmClients.name": LLM_CLIENT,
        "plugins": PLUGINS,
        "extensions": (EXTENSION_KIND,),
        "mcpClients": (SAMKinds.MCP_CLIENT.value,),
        "vectorsearches": (SAMKinds.VECTORSEARCH.value,),
        "guardrails": GUARDRAIL,
        "apiKey": SECRET,
        "config.authentication.secret": SECRET,
    },
    SAMKinds.ORCHESTRATOR.value: {"config.harnesses.llmClientName": LLM_CLIENT},
    SAMKinds.INTERVIEW.value: {"order.catalog": (SAMKinds.CATALOG.value,)},
    SAMKinds.STATIC_PLUGIN.value: PLUGIN_REFERENCES,
    SAMKinds.SKILL_PLUGIN.value: PLUGIN_REFERENCES,
    SAMKinds.API_PLUGIN.value: {**PLUGIN_REFERENCES, "connection": API_CONNECTION},
    # a Database makes an SqlConnection of its own name, which the plugin names.
    SAMKinds.SQL_PLUGIN.value: {
        **PLUGIN_REFERENCES,
        "connection": (SAMKinds.SQL_CONNECTION.value, SAMKinds.DATABASE.value),
    },
    SAMKinds.WEBSEARCH_PLUGIN.value: {**PLUGIN_REFERENCES, "websearchData.search.apiKey": SECRET},
    SAMKinds.IMAGE_SEARCH_PLUGIN.value: {**PLUGIN_REFERENCES, "imageSearchData.apiKey": SECRET},
    SAMKinds.FILE_LIBRARY_PLUGIN.value: {
        **PLUGIN_REFERENCES,
        "fileLibraryData.source.fileStore.name": (SAMKinds.FILE_STORE.value,),
        "fileLibraryData.source.dropbox.clientSecret": SECRET,
        "fileLibraryData.source.oneDrive.clientSecret": SECRET,
        "fileLibraryData.source.googleDrive.serviceAccountKey": SECRET,
        "fileLibraryData.source.s3.cloudfront.privateKey": SECRET,
    },
    SAMKinds.API_CONNECTION.value: {"connection.apiKey": SECRET, "connection.proxyPassword": SECRET},
    SAMKinds.SQL_CONNECTION.value: {
        "connection.password": SECRET,
        "connection.proxyPassword": SECRET,
        "connection.sslKey": SECRET,
    },
    SAMKinds.MCP_CLIENT.value: {"config.credentials": SECRET, "config.oauth.clientSecret": SECRET},
    SAMKinds.GUARDRAIL.value: {"config.provider": PROVIDER},
    SAMKinds.VECTORSEARCH.value: {
        "config.vectorstore_name": (SAMKinds.VECTORSTORE.value,),
        "config.auth_secret_name": SECRET,
    },
    SAMKinds.VECTORSTORE.value: {"connection": API_CONNECTION, "embeddings.provider": PROVIDER},
    SAMKinds.PROVIDER.value: {"provider.api_key": SECRET},
    SAMKinds.PROXY.value: {
        "provider": PROVIDER,
        "apiKey": SECRET,
        "customDomain": CUSTOM_DOMAIN,
        "guardrails": GUARDRAIL,
    },
    SAMKinds.LLM_HOST.value: {
        "compute": (SAMKinds.LLM_HOST_COMPUTE.value,),
        "model.tokenSecret": SECRET,
        "network.apiKeySecret": SECRET,
    },
}
"""
The fields of each kind's ``spec`` that name other resources, and the kinds that the name may be of.

A path crosses lists: ``config.harnesses.llmClientName`` is that field of each harness. The kinds that aren't here name no
other resource.
"""


@dataclass(frozen=True)
class Reference:
    """A resource that a manifest names: its name, and the kinds that the field may name."""

    kinds: tuple[str, ...]
    name: str


@dataclass(frozen=True)
class PlannedManifest:
    """A manifest of the app, as far as the tree needs it."""

    path: str
    identity: ManifestIdentity
    references: tuple[Reference, ...] = ()
    is_deployed: bool = False
    """Whether it is an LLMClient that the manifest says to deploy."""

    domain_name: str = ""
    """A CustomDomain's domain, by which an LLMClient names it, or empty."""


@dataclass
class PlanNode:
    """A node of the tree."""

    kinds: tuple[str, ...]
    """Its kind, or the kinds that it may be of, if the app has no manifest of it."""

    name: str
    """Its name, or empty for what Smarter makes, e.g. a DNS record."""

    path: str = ""
    """Its manifest's path, or empty for a resource that the app uses without declaring it."""

    children: list["PlanNode"] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """Its kind.

        One of the kinds of plugin, before it is known which, is a ``Plugin``.
        """
        if self.kinds == PLUGINS:
            return SAMKinds.STATIC_PLUGIN.value
        return self.kinds[0]


def values_at(value: Optional[JsonValue], keys: list[str]) -> Iterator[str]:
    """
    Yield the names at a path of a manifest's ``spec``.

    :param value: The ``spec``, or a part of it.
    :param keys: The keys that lead from there to the names.
    :returns: The names, without empty ones. Anything else that is there is ignored.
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
    Return the resources that a manifest names, each once.

    :param kind: The manifest's kind.
    :param spec: Its ``spec``.
    :returns: The resources, in the order of :data:`REFERENCES`.
    """
    # a dict keeps the order, which a set doesn't.
    found: dict[Reference, None] = {}
    for path, kinds in REFERENCES.get(kind, {}).items():
        for name in values_at(spec, path.split(".")):
            found[Reference(kinds=kinds, name=name)] = None
    return tuple(found)


def says_deployed(kind: str, spec: JsonValue) -> bool:
    """
    Return whether a manifest is an LLMClient's, and says to deploy it.

    :param kind: The manifest's kind.
    :param spec: Its ``spec``.
    :returns: True if it does.
    """
    value = spec
    for key in ("config", "prompt", "deployed"):
        if not isinstance(value, dict):
            return False
        value = value.get(key)
    return kind == SAMKinds.LLM_CLIENT.value and value is True


def planned_manifest(path: str, identity: ManifestIdentity, content: str) -> PlannedManifest:
    """
    Read a manifest.

    :param path: Its path in the app's repository.
    :param identity: Its kind and name, as the project knows them.
    :param content: Its text.
    :returns: The manifest. One that can't be read, e.g. while the person is changing it in their editor, names no other
        resource.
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
    """Builds the tree of an app from its manifests."""

    def __init__(self, name: str, manifests: Iterable[PlannedManifest]):
        """
        Remember the manifests.

        :param name: The app's name.
        :param manifests: Its manifests.
        """
        self.name = name
        self.manifests = {manifest.identity: manifest for manifest in manifests}
        self.by_domain = {
            manifest.domain_name: manifest for manifest in self.manifests.values() if manifest.domain_name
        }
        self.count = 0

    def declared(self, reference: Reference) -> Optional[PlannedManifest]:
        """
        Return the app's own manifest of a resource that one of its manifests names.

        :param reference: The reference.
        :returns: The manifest, or None if the app declares no such resource.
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
        Return a manifest's node, with the nodes of what its resource uses.

        :param manifest: The manifest.
        :param ancestors: The resources above it in the tree. One of them that is named again is a leaf, so that two
            LLMClients that ask each other end the tree.
        :returns: The node.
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
        Return the manifests that are directly beneath the app.

        :returns: Those that no other manifest names, by path. Of resources that name each other in a circle, which nothing
            else names, the first is among them, so that every manifest is in the tree.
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
        Return the app's tree.

        :returns: The root, the app, whose children are what a person uses it through.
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
    "PLUGINS",
    "REFERENCES",
    "S3_KIND",
    "STORAGE_KINDS",
    "TLS_KIND",
    "AppPlan",
    "PlanNode",
    "PlannedManifest",
    "Reference",
    "planned_manifest",
    "references_of",
    "says_deployed",
    "values_at",
]
