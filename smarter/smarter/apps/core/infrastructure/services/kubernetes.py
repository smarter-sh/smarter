"""
The Kubernetes service: how Smarter runs its customers' chatbots and models on the platform's cluster.

Smarter deploys workloads while people use it. Deploying an LLMClient gives it a web address, which requires an Ingress
and a TLS certificate. Deploying a self-hosted LLM or a vectorstore starts a server and reserves a disk for it. The
Kubernetes cluster hosts all of these. This module creates, reads and deletes them, by running `kubectl
<https://kubernetes.io/docs/reference/kubectl/>`__.

The cluster can be in any cloud. Only its credentials depend on the cloud, so the service is implemented once, and the
cloud provider contributes a kubeconfig and a token.

**What it provides**

- :class:`KubernetesService`: the operations, available as
  :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.kubernetes``.
- :class:`KubectlKubernetesService`: the implementation that every real platform uses.
- :class:`InMemoryKubernetesService`: a cluster in memory, for tests, installed with :func:`configure_kubernetes`.
- :func:`billable_resources`, :func:`redacted_manifest` and :func:`manifest_kinds`: what a manifest costs, how it can be
  logged, and what it contains.
- :func:`traefik_router_middlewares`: the annotation that applies the platform's rate limits to an Ingress.

**How it works**

For example, an LLMClient is deployed at ``support.3141-5926-5359.api.example.com``:

1. The deployment task renders the manifest of an Ingress for the host, and passes it to
   :meth:`KubernetesService.apply_manifest`.
2. The service confirms that it can read the environment's namespace (:attr:`KubectlKubernetesService.ready`), logs the
   manifest without the values of its Secrets, and runs ``kubectl apply``.
3. cert-manager, which runs in the cluster, finds the new Ingress, obtains a certificate for the host, and saves it in a
   Secret named ``support.3141-5926-5359.api.example.com-tls``.
4. The task calls :meth:`KubernetesService.verify_ingress_resources` until the Ingress, the certificate and the Secret
   all exist.

**Rules**

- **Check readiness before applying.** On a cluster that is not ready, ``apply_manifest()`` logs an error and returns
  normally. A caller that must know tests ``ready`` first.
- **Reading does not raise.** A resource that does not exist and a cluster that cannot be reached both return None.
  :meth:`KubernetesService.find_resources` distinguishes the two for a whole kind.
- **Billable resources are announced** with the signals of :mod:`smarter.apps.core.infrastructure.signals`, and so reach
  the ledger.
- **kubectl refuses to run in the unit tests**, because the cluster credentials of the Smarter containers are real.
"""

import os
import subprocess
import time
from abc import abstractmethod
from typing import TYPE_CHECKING, Callable, Optional

import yaml

from smarter.common.conf import smarter_settings
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from ..const import BILLABLE_KUBERNETES_KINDS, InfrastructureServiceNames
from ..exceptions import InfrastructureConfigurationError, KubernetesServiceError
from ..signals import resource_applied
from .base import InfrastructureService, refuse_in_unit_tests

if TYPE_CHECKING:
    from ..providers.base import CloudProvider

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

RESOURCE_TYPE_PREFIX = "kubernetes"

SERVICE_ACCOUNT_DIRECTORY = "/var/run/secrets/kubernetes.io/serviceaccount"
"""Where Kubernetes mounts a pod's ServiceAccount token and the cluster's CA certificate."""

TRAEFIK_ROUTER_MIDDLEWARES = ("https-redirect", "ratelimit", "inflightreq")
"""
The Traefik Middlewares that every Ingress Smarter creates names, in the order Traefik runs them.

``https-redirect`` sends plain HTTP to HTTPS. ``ratelimit`` and ``inflightreq`` limit what one
client address may send, and keep open, before Django sees the request. They live in the
environment's namespace, where the smarter-infrastructure ``smarter`` module creates them, in every
environment. Traefik drops a router whose middleware doesn't exist, so a host answers 404 in a
namespace that lacks one of them.
"""


def traefik_router_middlewares(namespace: str) -> str:
    """
    Return the value of an Ingress's ``traefik.ingress.kubernetes.io/router.middlewares`` annotation.

    Traefik names a Middleware of the Kubernetes CRD provider ``<namespace>-<name>@kubernetescrd``. For the namespace
    ``smarter-platform-prod``, the value begins with ``smarter-platform-prod-https-redirect@kubernetescrd``.

    :param namespace: The environment's namespace, which contains the Middlewares.
    :returns: The names of :data:`TRAEFIK_ROUTER_MIDDLEWARES` in this form, separated by commas.
    """
    names = [f"{namespace}-{middleware}@kubernetescrd" for middleware in TRAEFIK_ROUTER_MIDDLEWARES]
    annotation = ",".join(names)
    return annotation


def in_cluster_server() -> Optional[str]:
    """
    Return the URL of the Kubernetes API server, if Smarter runs in a pod that has a ServiceAccount token.

    Kubernetes sets ``KUBERNETES_SERVICE_HOST`` and ``KUBERNETES_SERVICE_PORT`` in every pod, and mounts the token in
    :data:`SERVICE_ACCOUNT_DIRECTORY`, unless the pod sets ``automountServiceAccountToken`` to false.

    :returns: The URL, e.g. ``https://10.100.0.1:443``, or None outside a cluster, or if the pod has no token.
    """
    host = os.environ.get("KUBERNETES_SERVICE_HOST")
    if not host:
        return None
    token_path = os.path.join(SERVICE_ACCOUNT_DIRECTORY, "token")
    if not os.path.isfile(token_path):
        return None
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    if ":" in host:
        # an IPv6 address
        host = f"[{host}]"
    url = f"https://{host}:{port}"
    return url


KUBECTL_UNAUTHORIZED_MARKERS = (
    "(Unauthorized)",
    "must be logged in to the server",
    "asked for the client to provide credentials",
)
"""What kubectl's stderr says when the cluster refuses its credentials (HTTP 401), e.g. an expired token."""

KUBECTL_FORBIDDEN_MARKERS = ("(Forbidden)", " is forbidden:")
"""What kubectl's stderr says when its credentials aren't allowed to do something (HTTP 403)."""

KUBECTL_UNREACHABLE_MARKERS = (
    "Unable to connect to the server",
    "The connection to the server",
)
"""What kubectl's stderr says when it can't reach the api server."""

KUBECTL_NOT_FOUND_MARKERS = ("(NotFound)", " not found")
"""What kubectl's stderr says when a resource doesn't exist (HTTP 404)."""


def stderr_has(stderr: str, markers: tuple[str, ...]) -> bool:
    """
    Return whether kubectl's error output contains one of several phrases.

    :param stderr: The error output of kubectl.
    :param markers: The phrases to look for, e.g. :data:`KUBECTL_NOT_FOUND_MARKERS`.
    :returns: True if the output contains at least one of them.
    """
    for marker in markers:
        if marker in stderr:
            return True
    return False


def kubectl_namespace_problem(namespace: str, stderr: str) -> str:
    """
    Explain why ``kubectl get namespace`` failed, from kubectl's error output.

    Four different problems produce the same non-zero exit status: the namespace does not exist, the cluster rejects the
    credentials, the credentials do not permit reading the namespace, or the API server cannot be reached. Only the
    error output distinguishes them. The credentials are examined first, because a rejected request never reveals
    whether the namespace exists. If the output matches none of the known phrases, the explanation lists the possible
    causes instead of naming the wrong one (issue #1105).

    :param namespace: The namespace that kubectl tried to read.
    :param stderr: The error output of kubectl.
    :returns: The cause, as a sentence without a final period.
    """
    if stderr_has(stderr, KUBECTL_UNAUTHORIZED_MARKERS):
        return (
            f"the cluster refused kubectl's credentials (Unauthorized), so it could not read the namespace {namespace}"
        )
    if stderr_has(stderr, KUBECTL_FORBIDDEN_MARKERS):
        return f"kubectl's credentials are not allowed to read the namespace {namespace} (Forbidden)"
    if stderr_has(stderr, KUBECTL_UNREACHABLE_MARKERS):
        return f"kubectl could not reach the cluster's api server, so it could not read the namespace {namespace}"
    if stderr_has(stderr, KUBECTL_NOT_FOUND_MARKERS):
        return f"the namespace {namespace} does not exist"
    problem = (
        f"kubectl could not read the namespace {namespace}: it does not exist, "
        "or the cluster refused kubectl's credentials or their permissions"
    )
    return problem


def listed_names(output: str) -> list[tuple[str, str]]:
    """
    Return the resources that ``kubectl get -o name`` listed.

    kubectl prints one resource per line, as ``<kind>/<name>``, or as ``<kind>.<api group>/<name>`` for a kind outside
    the core API group, e.g. ``statefulset.apps/qdrant``.

    :param output: The output of kubectl.
    :returns: The kind, in lower case and without its API group, and the name of each resource.
    """
    retval: list[tuple[str, str]] = []
    for line in output.split():
        qualified_kind, _, name = line.partition("/")
        kind = qualified_kind.split(".")[0].lower()
        retval.append((kind, name))
    return retval


def billable_resources(manifest: str) -> list[tuple[str, str]]:
    """
    Return the resources of a manifest for which the cloud provider will charge.

    - A PersistentVolumeClaim creates a block storage volume.
    - A StatefulSet with ``volumeClaimTemplates`` creates one volume for each replica.
    - A Service of type LoadBalancer creates a cloud load balancer.

    :param manifest: A Kubernetes manifest, which can contain several YAML documents.
    :returns: The kind, in lower case, and the name of each, e.g. ``("persistentvolumeclaim", "data")``. The list is
        empty if the manifest is not valid YAML.
    """
    retval: list[tuple[str, str]] = []
    try:
        documents = [doc for doc in yaml.safe_load_all(manifest) if isinstance(doc, dict)]
    except yaml.YAMLError:
        return retval
    for doc in documents:
        kind = str(doc.get("kind", "")).lower()
        metadata = doc.get("metadata") or {}
        name = str(metadata.get("name", ""))
        spec = doc.get("spec") or {}
        if kind in BILLABLE_KUBERNETES_KINDS:
            retval.append((kind, name))
        elif kind == "statefulset" and spec.get("volumeClaimTemplates"):
            retval.append((kind, name))
        elif kind == "service" and spec.get("type") == "LoadBalancer":
            retval.append((kind, name))
    return retval


def redacted_manifest(manifest: str) -> str:
    """
    Return a copy of a manifest that can be logged, with the values of its Secrets replaced by ``<redacted>``.

    The ``data`` and ``stringData`` of a Secret contain credentials, e.g. the API key of a self-hosted LLM, in plain
    text or in base64. The names of the values are kept.

    :param manifest: A Kubernetes manifest, which can contain several YAML documents.
    :returns: The redacted manifest, or a placeholder if the manifest is not valid YAML.
    """
    try:
        documents = list(yaml.safe_load_all(manifest))
    except yaml.YAMLError:
        return "<a manifest that is not valid YAML, not logged>"
    for doc in documents:
        if isinstance(doc, dict) and str(doc.get("kind", "")).lower() == "secret":
            for field in ("data", "stringData"):
                if isinstance(doc.get(field), dict):
                    doc[field] = {key: "<redacted>" for key in doc[field]}
    return yaml.safe_dump_all(documents, sort_keys=False)


def manifest_kinds(manifest: str) -> list[str]:
    """
    Return the kinds of the resources in a manifest.

    :param manifest: A Kubernetes manifest, which can contain several YAML documents.
    :returns: The kinds, in the order of the documents, e.g. ``["Ingress"]``. The list is empty if the manifest is not
        valid YAML.
    """
    try:
        return [str(doc.get("kind")) for doc in yaml.safe_load_all(manifest) if isinstance(doc, dict)]
    except yaml.YAMLError:
        return []


class KubernetesService(InfrastructureService):
    """
    The Kubernetes cluster on which the platform runs what its users deploy.

    A cluster is a group of servers that run containers, and Kubernetes decides which server runs what. An operator
    normally creates it with Terraform, and several environments of Smarter can share it, each in its own namespace.
    Smarter asks the cluster for *resources*: an Ingress publishes a chatbot at a host name, a StatefulSet runs a
    vectorstore, and a PersistentVolumeClaim reserves the disk on which it keeps its data. Kubernetes then creates
    whatever the resource describes, and keeps it running.

    :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.kubernetes`` returns the service. Its operations
    are in three groups:

    - **Change the cluster**: :meth:`apply_manifest`, :meth:`delete_resource` and :meth:`delete_resources`.
    - **Read it**: :meth:`get_resource`, :meth:`get_resources`, :meth:`list_resources`, :meth:`find_resources` and
      :meth:`get_pod_logs`.
    - **Publish a host**: :meth:`verify_ingress_resources` and :meth:`delete_ingress_resources`, which treat a host's
      Ingress, certificate and Secret as one unit.

    A subclass implements the abstract methods of the first two groups. The third is built on them here. A resource is
    represented as the dict that ``kubectl get -o json`` prints, not as an object of a Kubernetes library.
    """

    service_name = InfrastructureServiceNames.KUBERNETES
    error_class = KubernetesServiceError

    certificate_wait_seconds: float = 60
    """Seconds between the checks of a cert-manager certificate, in :meth:`verify_ingress_resources`."""

    # --------------------------------------------------------------------------
    # primitives
    # --------------------------------------------------------------------------
    @abstractmethod
    def apply_manifest(self, manifest: str) -> None:
        """
        Create the resources of a manifest, or update those that exist.

        :param manifest: The manifest, which can contain several YAML documents.
        :raises KubernetesServiceError: If the cluster rejects the manifest.
        """

    @abstractmethod
    def get_resource(self, kind: str, name: str, namespace: Optional[str]) -> Optional[SmarterDictType]:
        """
        Return a resource of the cluster.

        :param kind: The kind, e.g. ``ingress``.
        :param name: The name of the resource.
        :param namespace: The namespace, or None for a kind that has none, e.g. ``clusterissuer``.
        :returns: The resource, as ``kubectl get -o json`` prints it, or None if it does not exist or the cluster is
            unavailable.
        """

    def get_resources(self, resources: list[tuple[str, str]], namespace: str) -> dict[tuple[str, str], SmarterDictType]:
        """
        Return several resources of a namespace.

        This implementation reads them one at a time. A subclass can override it to read them in one request.

        :param resources: The kind and the name of each resource, with the kind in lower case, e.g. ``("ingress",
            "app")``.
        :param namespace: The namespace.
        :returns: The resources that exist, by kind and name. Those that do not exist are absent.
        """
        retval: dict[tuple[str, str], SmarterDictType] = {}
        for kind, name in resources:
            resource = self.get_resource(kind, name, namespace)
            if resource is not None:
                retval[(kind, name)] = resource
        return retval

    @abstractmethod
    def list_resources(self, kind: str, namespace: str, selector: Optional[str] = None) -> list[SmarterDictType]:
        """
        Return the resources of a kind, or those of them that match a label selector.

        The list is also empty if the cluster cannot be read. Use :meth:`find_resources` to distinguish the two.

        :param kind: The kind, e.g. ``pods``.
        :param namespace: The namespace.
        :param selector: A label selector, e.g. ``app=qdrant``, or None for every resource of the kind.
        :returns: The resources, or an empty list.
        """

    # pylint: disable=W0613
    def find_resources(self, kind: str, namespace: Optional[str] = None) -> Optional[list[SmarterDictType]]:
        """
        Return every resource of a kind, and distinguish a kind without resources from one that cannot be listed.

        The inventory requires the difference: it records the resources that no longer exist as destroyed, and must not
        do so merely because the cluster is unavailable. This implementation cannot list resources, and always returns
        None.

        :param kind: The kind, e.g. ``node``.
        :param namespace: The namespace, or None for a kind that has none, such as ``node``.
        :returns: The resources, or None if they cannot be listed, e.g. because the cluster is unavailable, or the
            CustomResourceDefinition of the kind is not installed.
        """
        return None

    @abstractmethod
    def delete_resource(self, kind: str, name: str, namespace: Optional[str]) -> bool:
        """
        Delete a resource by its name.

        :param kind: The kind, e.g. ``ingress``.
        :param name: The name of the resource.
        :param namespace: The namespace, or None for a kind that has none, e.g. ``clusterissuer``.
        :returns: True if the resource no longer exists, including if it did not exist before.
        """

    @abstractmethod
    def delete_resources(self, kinds: list[str], namespace: str, selector: str) -> bool:
        """
        Delete the resources of several kinds that match a label selector.

        The method can be repeated safely. The selector is required, so that a mistake cannot empty a namespace.

        :param kinds: The kinds, e.g. ``["statefulset", "service"]``.
        :param namespace: The namespace.
        :param selector: A label selector, e.g. ``app=qdrant``.
        :returns: True if no matching resource remains, including if there was none.
        """

    @abstractmethod
    def get_pod_logs(
        self, namespace: str, selector: str, container: Optional[str] = None, tail: int = 200
    ) -> Optional[str]:
        """
        Return the most recent log lines of the pods that match a label selector.

        :param namespace: The namespace.
        :param selector: A label selector, e.g. ``app=qdrant``.
        :param container: The container, or None for the default container of each pod.
        :param tail: The maximum number of lines of each pod.
        :returns: The log lines, or None if they cannot be read.
        """

    def _sleep(self, seconds: float) -> None:
        """
        Wait between two checks of a certificate, in a method of its own so that a test can replace it.

        :param seconds: The time to wait, in seconds.
        """
        time.sleep(seconds)

    # --------------------------------------------------------------------------
    # resources
    # --------------------------------------------------------------------------
    def verify_ingress(self, name: str, namespace: str) -> bool:
        """
        Return whether an Ingress exists.

        :param name: The name of the Ingress, which is the host that it publishes.
        :param namespace: The namespace of the Ingress.
        :returns: True if it exists. False if it does not, or if the cluster is unavailable.
        """
        return self.get_resource("ingress", name, namespace) is not None

    def verify_secret(self, name: str, namespace: str) -> bool:
        """
        Return whether a Secret exists, without examining its values.

        :param name: The name of the Secret.
        :param namespace: The namespace of the Secret.
        :returns: True if it exists. False if it does not, or if the cluster is unavailable.
        """
        return self.get_resource("secret", name, namespace) is not None

    def verify_certificate(self, name: str, namespace: str) -> bool:
        """
        Return whether a cert-manager Certificate exists and has been issued.

        :param name: The name of the Certificate, e.g. ``example.com-tls``.
        :param namespace: The namespace of the Certificate.
        :returns: True if its ``Ready`` condition is true.
        """
        return self._certificate_ready(self.get_resource("certificate", name, namespace), name, namespace)

    def _certificate_ready(self, certificate: Optional[SmarterDictType], name: str, namespace: str) -> bool:
        """
        Return whether a cert-manager Certificate has been issued, i.e. whether its ``Ready`` condition is true.

        If it has not, the ``reason`` and the ``message`` of the condition are logged. They contain cert-manager's
        explanation of a certificate that cannot be issued, e.g. a rate limit of the certificate authority (issue
        #1336).

        :param certificate: The Certificate, or None if it does not exist.
        :param name: The name of the Certificate, for the log.
        :param namespace: The namespace of the Certificate, for the log.
        :returns: True if it is issued. False if it is not, or does not exist.
        """
        if certificate is None:
            return False
        status = certificate.get("status") or {}
        conditions = status.get("conditions") or []
        ready_condition: SmarterDictType = {}
        for condition in conditions:
            if condition.get("type") == "Ready":
                ready_condition = condition
                break
        ready = ready_condition.get("status")
        if str(ready).lower() == "true":
            logger.info("certificate %s %s is issued", namespace, name)
            return True
        logger.warning(
            "certificate %s %s is not ready: %s, reason: %s, message: %s",
            namespace,
            name,
            ready,
            ready_condition.get("reason"),
            ready_condition.get("message"),
        )
        return False

    def verify_ingress_resources(
        self, hostname: str, namespace: str, max_attempts: int = 30
    ) -> tuple[bool, bool, bool]:
        """
        Return whether the Ingress, the certificate and the TLS Secret of a host exist.

        The Ingress has the name of the host. The Certificate and the Secret are both named ``<host>-tls``. The three
        are read once, and only the certificate is then checked again, because cert-manager needs time to have it
        issued. The results for the Ingress and the Secret are therefore those of the first check.

        :param hostname: The host, e.g. ``example.3141-5926-5359.api.example.com``.
        :param namespace: The namespace.
        :param max_attempts: The maximum number of checks of the certificate, :attr:`certificate_wait_seconds` apart. A
            Celery task passes 1 and schedules itself again, so that it does not occupy its worker.
        :returns: Three values: whether the Ingress exists, whether the certificate is issued, and whether the Secret
            exists.
        """
        secret_name = f"{hostname}-tls"
        # one request for all three: each kubectl call also fetches a cluster token, which is slow.
        found = self.get_resources(
            [("ingress", hostname), ("certificate", secret_name), ("secret", secret_name)], namespace
        )
        ingress_verified = ("ingress", hostname) in found
        secret_verified = ("secret", secret_name) in found
        certificate_verified = self._certificate_ready(found.get(("certificate", secret_name)), secret_name, namespace)
        for _ in range(1, max(1, max_attempts)):
            if certificate_verified:
                break
            self._sleep(self.certificate_wait_seconds)
            certificate_verified = self.verify_certificate(secret_name, namespace)
        return ingress_verified, certificate_verified, secret_verified

    def delete_ingress(self, name: str, namespace: str) -> bool:
        """
        Delete an Ingress, after which its host is no longer published.

        :param name: The name of the Ingress.
        :param namespace: The namespace of the Ingress.
        :returns: True if it no longer exists.
        """
        return self.delete_resource("ingress", name, namespace)

    def delete_certificate(self, name: str, namespace: str) -> bool:
        """
        Delete a cert-manager Certificate, but not the Secret that contains the issued certificate.

        :param name: The name of the Certificate.
        :param namespace: The namespace of the Certificate.
        :returns: True if it no longer exists.
        """
        return self.delete_resource("certificate", name, namespace)

    def delete_secret(self, name: str, namespace: str) -> bool:
        """
        Delete a Secret.

        :param name: The name of the Secret.
        :param namespace: The namespace of the Secret.
        :returns: True if it no longer exists.
        """
        return self.delete_resource("secret", name, namespace)

    def delete_ingress_resources(self, hostname: str, namespace: str) -> tuple[bool, bool, bool]:
        """
        Delete the Ingress, the certificate and the TLS Secret of a host.

        Each is deleted even if deleting another one fails.

        :param hostname: The host, e.g. ``example.3141-5926-5359.api.example.com``.
        :param namespace: The namespace.
        :returns: Three values: whether the Ingress, the Certificate and the Secret no longer exist.
        """
        secret_name = f"{hostname}-tls"
        return (
            self.delete_ingress(hostname, namespace),
            self.delete_certificate(secret_name, namespace),
            self.delete_secret(secret_name, namespace),
        )


class KubectlKubernetesService(KubernetesService):
    """
    The platform's real cluster, which the service controls by running the ``kubectl`` command.

    Every operation is one ``kubectl`` process, as if an operator had typed the command. :func:`get_kubernetes` creates
    one instance for each Python process, for the configured cloud provider.

    **How kubectl authenticates**

    - **In a pod**, as the pod's ServiceAccount (see :func:`in_cluster_server`). Smarter then has the permissions of the
      Helm chart's Role and ClusterRole and no others, and needs no kubeconfig.
    - **Elsewhere**, e.g. on a developer's computer, with the kubeconfig that the cloud provider writes
      (:meth:`~smarter.apps.core.infrastructure.providers.base.CloudProvider.update_kubeconfig`), and a token that the
      provider creates (:meth:`~smarter.apps.core.infrastructure.providers.base.CloudProvider.get_kubernetes_token`).
    - **Without a provider**, with the kubeconfig that is already in place.

    **Readiness**

    The service is ready when kubectl is configured and can read the environment's namespace,
    ``smarter_settings.environment_namespace``. Both results are kept once they succeed, so a cluster that becomes
    unavailable later is still reported as ready, and its operations fail individually. A failed check is repeated the
    next time.

    :param provider: The cloud provider that supplies the credentials, or None if a kubeconfig is already in place.
    :param allow_in_tests: True to permit kubectl in the unit tests, normally with ``subprocess`` mocked.
    """

    def __init__(self, provider: Optional["CloudProvider"] = None, allow_in_tests: bool = False, **kwargs):
        super().__init__(provider_name=provider.provider_name if provider else "kubectl", **kwargs)
        self.provider = provider
        self.allow_in_tests = allow_in_tests
        self._configured = False
        self._namespace_verified = False
        self._namespace_unverified_reason: Optional[str] = None
        self._kubeconfig: Optional[SmarterDictType] = None
        self._token: Optional[str] = None
        self._token_expires: float = 0.0

    # --------------------------------------------------------------------------
    # readiness
    # --------------------------------------------------------------------------
    @property
    def configured(self) -> bool:
        """
        Whether kubectl has what it needs to authenticate with the cluster.

        Outside a pod, the first check makes the provider write the kubeconfig. A successful result is kept.
        """
        if not self._configured:
            if self.provider is None:
                logger.info("kubectl is configured: it uses the kubeconfig that is already in place.")
                self._configured = True
            elif in_cluster_server():
                logger.info("kubectl is configured: it authenticates with the pod's ServiceAccount.")
                self._configured = True
            else:
                try:
                    self._configured = self.provider.update_kubeconfig()
                except InfrastructureConfigurationError as e:
                    logger.debug("%s", e)
                    self._configured = False
        return self._configured

    @property
    def namespace_verified(self) -> bool:
        """
        Whether kubectl has read the environment's namespace, ``smarter_settings.environment_namespace``.

        A successful result is kept. After a failure, :attr:`namespace_unverified_reason` contains the cause.
        """
        if not self._namespace_verified:
            namespace = smarter_settings.environment_namespace
            problem = self.namespace_problem(namespace)
            self._namespace_unverified_reason = problem
            self._namespace_verified = problem is None
            if self._namespace_verified:
                logger.info("kubectl connected to the cluster: the namespace %s exists.", namespace)
        return self._namespace_verified

    @property
    def namespace_unverified_reason(self) -> Optional[str]:
        """
        The reason that the last check of the environment's namespace failed, or None if it succeeded or was not made.

        :type: Optional[str]
        """
        return self._namespace_unverified_reason

    @property
    def ready(self) -> bool:
        """
        Whether kubectl is configured for the cluster and can read the environment's namespace.

        The result is recorded with :meth:`connection_state`, which sends a signal when it changes. The signal's error
        names the cause of a failure, as :meth:`namespace_problem` describes it: the namespace does not exist, the
        credentials are rejected or insufficient, or the cluster cannot be reached.
        """
        if not self.configured:
            return self.connection_state(False, "kubectl is not configured for the cluster")
        if not self.namespace_verified:
            reason = self._namespace_unverified_reason or "kubectl could not read the namespace"
            return self.connection_state(False, reason)
        return self.connection_state(True)

    @property
    def kubeconfig_path(self) -> str:
        """The path of the platform's kubeconfig file, ``.kube/config`` in ``smarter_settings.data_directory``."""
        return os.path.join(smarter_settings.data_directory, ".kube", "config")

    @property
    def kubeconfig(self) -> SmarterDictType:
        """The contents of the platform's kubeconfig file, read once."""
        if self._kubeconfig is None:
            self._kubeconfig = get_readonly_yaml_file(self.kubeconfig_path)
        return self._kubeconfig

    # --------------------------------------------------------------------------
    # kubectl
    # --------------------------------------------------------------------------
    def _bearer_token(self) -> Optional[str]:
        """
        Return the token with which kubectl authenticates, or None for kubectl to use its kubeconfig.

        - In a pod, it is the token of the pod's ServiceAccount. The file is read each time, because Kubernetes replaces
          the token before it expires.
        - Elsewhere, the cloud provider creates it, and it is reused until it expires. Without it, the kubeconfig of an
          EKS cluster runs ``aws eks get-token`` for every kubectl command, which takes seconds on a busy worker.

        :returns: The token, or None if there is no provider, or the provider cannot create one.
        """
        if in_cluster_server():
            token_path = os.path.join(SERVICE_ACCOUNT_DIRECTORY, "token")
            with open(token_path, encoding="utf-8") as token_file:
                token = token_file.read().strip()
            return token
        if self.provider is None:
            return None
        if self._token is None or time.time() >= self._token_expires:
            result = self.provider.get_kubernetes_token()
            self._token, self._token_expires = result if result else (None, 0.0)
        return self._token

    def _kubectl(self, *args: str, stdin: Optional[str] = None) -> subprocess.CompletedProcess:
        """
        Run kubectl with the credentials of the platform.

        :param args: The arguments, e.g. ``"get", "ingress"``.
        :param stdin: The text to send to its standard input, e.g. a manifest, or None.
        :returns: The completed process. A non-zero exit status does not raise an exception.
        :raises InfrastructureConfigurationError: In the unit tests, unless ``allow_in_tests`` is True.
        """
        refuse_in_unit_tests("the Kubernetes cluster", self.allow_in_tests)
        command = ["kubectl", *args]
        server = in_cluster_server()
        if server:
            # the in-cluster api server and CA replace the kubeconfig's cluster, if there is one.
            certificate_authority = os.path.join(SERVICE_ACCOUNT_DIRECTORY, "ca.crt")
            command += ["--server", server, "--certificate-authority", certificate_authority]
        token = self._bearer_token()
        if token:
            # a request that has a token does not run the kubeconfig's exec command.
            command += ["--token", token]
        return subprocess.run(command, input=stdin, capture_output=True, text=True, check=False)  # nosec B603 B607

    def _kubectl_json_result(self, *args: str) -> tuple[Optional[SmarterDictType], str]:
        """
        Run kubectl with ``-o json``, and return its parsed output together with its error output.

        :param args: The arguments, without ``-o json``.
        :returns: Two values. The first is the parsed output, or None if kubectl failed, printed nothing, or printed
            something that is not JSON. The second is the error output if kubectl failed, or an empty string.
        """
        result = self._kubectl(*args, "-o", "json")
        if result.returncode != 0:
            logger.warning(
                "kubectl %s failed: %s",
                " ".join(args),
                result.stderr,
            )
            return None, result.stderr
        if not result.stdout.strip():
            return None, ""
        try:
            output = json.loads(result.stdout)
        except json.JSONDecodeError as e:
            logger.error(
                "kubectl %s returned invalid json: %s",
                " ".join(args),
                e,
            )
            return None, ""
        return output, ""

    def _kubectl_json(self, *args: str) -> Optional[SmarterDictType]:
        """
        Run kubectl with ``-o json``, and return its parsed output.

        :param args: The arguments, without ``-o json``.
        :returns: The output, or None if kubectl failed, printed nothing, or printed something that is not JSON.
        """
        output, _ = self._kubectl_json_result(*args)
        return output

    def namespace_problem(self, namespace: str) -> Optional[str]:
        """
        Return the reason that kubectl cannot read a namespace.

        :func:`kubectl_namespace_problem` derives the reason from kubectl's error output, so that a connection failure
        is reported with its real cause (issue #1105).

        :param namespace: The namespace.
        :returns: The cause, as a sentence without a final period, or None if the namespace exists.
        """
        if not self.configured:
            return "kubectl is not configured for the cluster"
        try:
            output, stderr = self._kubectl_json_result("get", "namespace", namespace)
        except InfrastructureConfigurationError as e:
            logger.debug("%s", e)
            return str(e)
        if output is not None:
            return None
        problem = kubectl_namespace_problem(namespace, stderr)
        return problem

    def verify_namespace(self, namespace: str) -> bool:
        """
        Return whether a namespace exists and can be read.

        :param namespace: The namespace.
        :returns: True if kubectl can read it. :meth:`namespace_problem` returns the reason if it cannot.
        """
        problem = self.namespace_problem(namespace)
        return problem is None

    def apply_manifest(self, manifest: str) -> None:
        """
        Create the resources of a manifest with ``kubectl apply``, or update those that exist.

        The manifest is logged first, with the values of its Secrets redacted. The resources that the cloud provider
        bills for (:func:`billable_resources`) are announced with the billable resource signals before and after, and
        ``resource_applied`` is then sent for the whole manifest.

        If the cluster is not ready, nothing is applied: the method logs an error, and returns normally.

        :param manifest: The manifest, which can contain several YAML documents.
        :raises KubernetesServiceError: If the cluster rejects the manifest.
        """
        logger.info(
            "applying a manifest to the cluster:\n%s",
            redacted_manifest(manifest),
        )
        if not self.ready:
            logger.error(
                "the cluster is not ready. The manifest was not applied.",
            )
            return None
        billable = [
            self.creating_resource(f"{RESOURCE_TYPE_PREFIX}.{kind}", name, billable=True)
            for kind, name in billable_resources(manifest)
        ]
        with self.operation("apply_manifest"):
            result = self._kubectl("apply", "-f", "-", stdin=manifest)
            if result.returncode != 0:
                raise KubernetesServiceError(f"Failed to apply manifest: {result.stderr}")
        for resource in billable:
            self.created_resource(resource, resource_id=resource["resource_name"])
        self.send(resource_applied, kinds=manifest_kinds(manifest))
        return None

    def get_resource(self, kind: str, name: str, namespace: Optional[str]) -> Optional[SmarterDictType]:
        """
        Return a resource, with ``kubectl get``.

        :param kind: The kind, e.g. ``ingress``.
        :param name: The name of the resource.
        :param namespace: The namespace, or None for a kind that has none, e.g. ``clusterissuer``.
        :returns: The resource, or None if it does not exist, kubectl fails, or the cluster is not ready.
        """
        if not self.ready:
            return None
        args = ["get", kind, name]
        if namespace:
            args += ["-n", namespace]
        resource = self._kubectl_json(*args, "--ignore-not-found")
        return resource

    def get_resources(self, resources: list[tuple[str, str]], namespace: str) -> dict[tuple[str, str], SmarterDictType]:
        """
        Return several resources of a namespace, with one ``kubectl get``.

        One command instead of several releases a Celery worker sooner. If the command fails, e.g. because the
        CustomResourceDefinition of one of the kinds is not installed, the resources are read one at a time, so that one
        unknown kind does not hide the others.

        :param resources: The kind and the name of each resource, with the kind in lower case, e.g. ``("ingress",
            "app")``.
        :param namespace: The namespace.
        :returns: The resources that exist, by kind and name. The dict is empty if the cluster is not ready.
        """
        if not resources or not self.ready:
            return {}
        refs = [f"{kind}/{name}" for kind, name in resources]
        result = self._kubectl("get", *refs, "-n", namespace, "--ignore-not-found", "-o", "json")
        if result.returncode != 0:
            logger.warning(
                "kubectl get %s failed: %s",
                " ".join(refs),
                result.stderr,
            )
            return super().get_resources(resources, namespace)
        if not result.stdout.strip():
            return {}
        try:
            output = json.loads(result.stdout)
        except json.JSONDecodeError as e:
            logger.error(
                "kubectl get %s returned invalid json: %s",
                " ".join(refs),
                e,
            )
            return {}
        # kubectl returns a List of several resources, or the resource itself when only one exists.
        if output.get("kind") == "List":
            items = output.get("items", [])
        else:
            items = [output]
        found: dict[tuple[str, str], SmarterDictType] = {}
        for item in items:
            item_kind = str(item.get("kind", "")).lower()
            metadata = item.get("metadata") or {}
            item_name = str(metadata.get("name", ""))
            found[(item_kind, item_name)] = item
        retval = {resource: found[resource] for resource in resources if resource in found}
        return retval

    def list_resources(self, kind: str, namespace: str, selector: Optional[str] = None) -> list[SmarterDictType]:
        """
        Return the resources of a kind, or those of them that match a label selector, with ``kubectl get``.

        :param kind: The kind, e.g. ``pods``.
        :param namespace: The namespace.
        :param selector: A label selector, e.g. ``app=qdrant``, or None for every resource of the kind.
        :returns: The resources, or an empty list if there are none, kubectl fails, or the cluster is not ready.
        """
        if not self.ready:
            return []
        args = ["get", kind, "-n", namespace]
        if selector:
            args += ["-l", selector]
        output = self._kubectl_json(*args)
        return (output or {}).get("items", [])

    def find_resources(self, kind: str, namespace: Optional[str] = None) -> Optional[list[SmarterDictType]]:
        """
        Return every resource of a kind, with ``kubectl get``, or None if they cannot be listed.

        :param kind: The kind, e.g. ``node``.
        :param namespace: The namespace, or None for a kind that has none.
        :returns: The resources, or None if kubectl fails, its output is not a list, or the cluster is not ready.
        """
        if not self.ready:
            return None
        args = ["get", kind] + (["-n", namespace] if namespace else [])
        result = self._kubectl(*args, "-o", "json")
        if result.returncode != 0:
            logger.warning(
                "kubectl %s failed: %s",
                " ".join(args),
                result.stderr,
            )
            return None
        try:
            items = json.loads(result.stdout).get("items")
        except (json.JSONDecodeError, AttributeError) as e:
            logger.error(
                "kubectl %s returned invalid json: %s",
                " ".join(args),
                e,
            )
            return None
        return items if isinstance(items, list) else None

    def delete_resource(self, kind: str, name: str, namespace: Optional[str]) -> bool:
        """
        Delete a resource by its name, with ``kubectl delete``.

        After a successful deletion, a destroyed signal updates the ledger. If the kind is in
        :data:`~smarter.apps.core.infrastructure.const.BILLABLE_KUBERNETES_KINDS`, a destroying signal is also sent
        before it.

        :param kind: The kind, e.g. ``ingress``.
        :param name: The name of the resource.
        :param namespace: The namespace, or None for a kind that has none, e.g. ``clusterissuer``.
        :returns: True if the resource no longer exists, including if it did not exist before. False if kubectl failed
            or the cluster is not ready.
        """
        if not self.ready:
            return False
        billable = kind.lower() in BILLABLE_KUBERNETES_KINDS
        resource = self.destroying_resource(f"{RESOURCE_TYPE_PREFIX}.{kind.lower()}", name, name, billable=billable)
        args = ["delete", kind, name]
        if namespace:
            args += ["-n", namespace]
        # --ignore-not-found: a resource that is already gone counts as deleted.
        result = self._kubectl(*args, "--ignore-not-found")
        if result.returncode != 0:
            logger.error(
                "failed to delete %s %s: %s",
                kind,
                name,
                result.stderr,
            )
            return False
        self.destroyed_resource(resource)
        return True

    def delete_resources(self, kinds: list[str], namespace: str, selector: str) -> bool:
        """
        Delete the resources of several kinds that match a label selector, with one ``kubectl delete``.

        kubectl first lists the resources that match, so that the signals name each of them, as
        :meth:`apply_manifest` and :meth:`delete_resource` do, and the ledger closes the row of each. A destroyed signal
        is sent for every resource, and a destroying signal for those whose kind is in
        :data:`~smarter.apps.core.infrastructure.const.BILLABLE_KUBERNETES_KINDS`.

        :param kinds: The kinds, e.g. ``["statefulset", "service"]``.
        :param namespace: The namespace.
        :param selector: A label selector, e.g. ``app=qdrant``. It is required, so that a mistake cannot empty a
            namespace.
        :returns: True if no matching resource remains. False if kubectl failed or the cluster is not ready.
        :raises KubernetesServiceError: If ``kinds`` or ``selector`` is empty.
        """
        if not kinds or not selector:
            raise KubernetesServiceError("delete_resources() requires kinds and a label selector.")
        if not self.ready:
            return False
        matching = ["-n", namespace, "-l", selector, "--ignore-not-found"]
        listing = self._kubectl("get", ",".join(kinds), *matching, "-o", "name")
        if listing.returncode != 0:
            logger.error(
                "failed to list %s %s, so nothing was deleted: %s",
                kinds,
                selector,
                listing.stderr,
            )
            return False
        resources = []
        for kind, name in listed_names(listing.stdout):
            billable = kind in BILLABLE_KUBERNETES_KINDS
            resource = self.destroying_resource(f"{RESOURCE_TYPE_PREFIX}.{kind}", name, name, billable=billable)
            resources.append(resource)
        result = self._kubectl("delete", ",".join(kinds), *matching)
        if result.returncode != 0:
            logger.error(
                "failed to delete %s %s: %s",
                kinds,
                selector,
                result.stderr,
            )
            return False
        for resource in resources:
            self.destroyed_resource(resource)
        return True

    def get_pod_logs(
        self, namespace: str, selector: str, container: Optional[str] = None, tail: int = 200
    ) -> Optional[str]:
        """
        Return the most recent log lines of the pods that match a label selector, with ``kubectl logs``.

        :param namespace: The namespace.
        :param selector: A label selector, e.g. ``app=qdrant``.
        :param container: The container, or None for the default container of each pod.
        :param tail: The maximum number of lines of each pod.
        :returns: The log lines, each after the name of its pod. If kubectl fails, its output and error output instead,
            which explain the reason, e.g. that a pod is still downloading its image. None if the cluster is not ready.
        """
        if not self.ready:
            return None
        args = ["logs", "-n", namespace, "-l", selector, "--tail", str(tail), "--prefix"]
        if container:
            args += ["-c", container]
        result = self._kubectl(*args)
        if result.returncode == 0:
            return result.stdout
        # the error explains why there are no logs, e.g. a pod that is still pulling its image.
        logger.warning(
            "failed to get the logs of %s: %s",
            selector,
            result.stderr,
        )
        return (result.stdout or "") + (result.stderr or "")


def matches_selector(item: SmarterDictType, selector: Optional[str]) -> bool:
    """
    Return whether the labels of a resource match a label selector, as ``kubectl get -l`` decides it.

    Only requirements of equality are supported, e.g. ``app.kubernetes.io/name=smarter,tier=web``, which are all that
    the platform uses. Every requirement must match.

    :param item: The resource, as ``kubectl get -o json`` prints it.
    :param selector: The selector. None and an empty string match every resource.
    :returns: True if every requirement matches a label of the resource.
    """
    if not selector:
        return True
    metadata = item.get("metadata") or {}
    labels = metadata.get("labels") or {}
    for requirement in selector.split(","):
        key, _, value = requirement.strip().partition("=")
        if labels.get(key) != value:
            return False
    return True


class InMemoryKubernetesService(KubernetesService):
    """
    A substitute for the cluster that keeps its resources in memory, for tests and local development.

    A test installs it with :func:`configure_kubernetes`, defines what the cluster contains, runs the code under test,
    and inspects what the code applied:

    .. code-block:: python

        cluster = InMemoryKubernetesService()
        cluster.items["ingress"] = [{"metadata": {"name": "app.example.com", "namespace": "smarter"}}]
        configure_kubernetes(lambda: cluster)
        infrastructure.kubernetes.verify_ingress("app.example.com", "smarter")  # True
        cluster.manifests  # every manifest that the code applied
        configure_kubernetes(None)

    It differs from a real cluster in three ways:

    - :meth:`apply_manifest` only records the manifest. The resources do not appear in ``items``.
    - It sends no resource signals, so the ledger is not updated.
    - A kind that is not a key of ``items`` cannot be listed. :meth:`find_resources` returns None for it, as for a real
      cluster that is unavailable.

    ``items`` contains lists of resources by kind, each in the form that ``kubectl get -o json`` prints.

    :param ready: Whether the cluster is ready. Pass False to test a platform without a cluster.
    :param provider_name: The name of the provider in signals and logs.
    """

    def __init__(self, ready: bool = True, provider_name: str = "memory", **kwargs):
        super().__init__(provider_name=provider_name, **kwargs)
        self._ready = ready
        self.items: dict[str, list[SmarterDictType]] = {}
        self.calls: list[tuple[str, Optional[str]]] = []
        """The (kind, namespace) of every :meth:`find_resources` and :meth:`list_resources` call, in order."""
        self.manifests: list[str] = []
        """Every manifest that :meth:`apply_manifest` received, in order."""

    @property
    def ready(self) -> bool:
        """Whether the cluster is ready, as set in the constructor."""
        return self._ready

    def _in(self, kind: str, namespace: Optional[str]) -> list[SmarterDictType]:
        """
        Return the resources of a kind in one namespace, or in every namespace.

        :param kind: The kind, e.g. ``pod``.
        :param namespace: The namespace, or None for every namespace, e.g. for a kind that has none.
        :returns: The resources, in the order of ``items``.
        """
        found = []
        for item in self.items.get(kind, []):
            if namespace is None:
                found.append(item)
                continue
            metadata = item.get("metadata") or {}
            if metadata.get("namespace") == namespace:
                found.append(item)
        return found

    def apply_manifest(self, manifest: str) -> None:
        """
        Record a manifest in :attr:`manifests`, without creating its resources.

        :param manifest: The manifest.
        """
        self.manifests.append(manifest)

    def get_resource(self, kind: str, name: str, namespace: Optional[str]) -> Optional[SmarterDictType]:
        """
        Return a resource of ``items``.

        :param kind: The kind, e.g. ``ingress``.
        :param name: The name of the resource.
        :param namespace: The namespace, or None to search every namespace.
        :returns: The first resource that matches, or None if there is none.
        """
        for item in self._in(kind, namespace):
            metadata = item.get("metadata") or {}
            if metadata.get("name") == name:
                return item
        return None

    def list_resources(self, kind: str, namespace: str, selector: Optional[str] = None) -> list[SmarterDictType]:
        """
        Return the resources of a kind that match a label selector, and record the call in :attr:`calls`.

        :param kind: The kind, e.g. ``pod``.
        :param namespace: The namespace.
        :param selector: A selector that :func:`matches_selector` supports, or None for every resource.
        :returns: The resources, or an empty list if there are none or the cluster is not ready.
        """
        self.calls.append((kind, namespace))
        if not self.ready:
            return []
        found = []
        for item in self._in(kind, namespace):
            if matches_selector(item, selector):
                found.append(item)
        return found

    def find_resources(self, kind: str, namespace: Optional[str] = None) -> Optional[list[SmarterDictType]]:
        """
        Return every resource of a kind, and record the call in :attr:`calls`.

        :param kind: The kind, e.g. ``node``.
        :param namespace: The namespace, or None for every namespace.
        :returns: The resources, or None if the cluster is not ready or the kind is not a key of ``items``.
        """
        self.calls.append((kind, namespace))
        if not self.ready:
            return None
        if kind not in self.items:
            return None
        return self._in(kind, namespace)

    def delete_resource(self, kind: str, name: str, namespace: Optional[str]) -> bool:
        """
        Remove a resource from ``items``.

        :param kind: The kind.
        :param name: The name of the resource.
        :param namespace: The namespace, or None to search every namespace.
        :returns: Always True, also for a resource that does not exist.
        """
        item = self.get_resource(kind, name, namespace)
        if item is not None:
            self.items[kind].remove(item)
        return True

    def delete_resources(self, kinds: list[str], namespace: str, selector: str) -> bool:
        """
        Remove the resources of several kinds that match a label selector from ``items``.

        :param kinds: The kinds, e.g. ``["ingress", "service"]``.
        :param namespace: The namespace.
        :param selector: A selector that :func:`matches_selector` supports.
        :returns: Always True.
        """
        for kind in kinds:
            matching = self.list_resources(kind, namespace, selector)
            for item in matching:
                self.items[kind].remove(item)
        return True

    def get_pod_logs(
        self, namespace: str, selector: str, container: Optional[str] = None, tail: int = 200
    ) -> Optional[str]:
        """
        Return no log lines, because the in-memory cluster runs no pods.

        :param namespace: Ignored.
        :param selector: Ignored.
        :param container: Ignored.
        :param tail: Ignored.
        :returns: An empty string.
        """
        return ""


_kubernetes_factory: Optional[Callable[[], KubernetesService]] = None
_kubernetes: Optional[KubernetesService] = None


def configure_kubernetes(factory: Optional[Callable[[], KubernetesService]]) -> None:
    """
    Set the function that creates the Kubernetes service, normally so that a test can replace the cluster.

    The current service is discarded, and the next call of :func:`get_kubernetes` creates another.

    :param factory: A function that returns the service, or None to restore the default, a
        :class:`KubectlKubernetesService` for the configured cloud provider.
    """
    global _kubernetes_factory, _kubernetes  # pylint: disable=global-statement
    _kubernetes_factory = factory
    _kubernetes = None


def get_kubernetes() -> KubernetesService:
    """
    Return the Kubernetes service of this process, and create it if necessary.

    The service is kept, because it remembers that kubectl is configured. A new one is created if the cloud provider was
    replaced, so that it never uses the credentials of the previous provider.

    :returns: The service that the function given to :func:`configure_kubernetes` created, or a
        :class:`KubectlKubernetesService` by default.
    """
    global _kubernetes  # pylint: disable=global-statement
    if _kubernetes_factory is not None:
        if _kubernetes is None:
            _kubernetes = _kubernetes_factory()
        return _kubernetes

    # pylint: disable=import-outside-toplevel
    from ..providers import get_provider

    provider = get_provider()
    if not isinstance(_kubernetes, KubectlKubernetesService) or _kubernetes.provider is not provider:
        _kubernetes = KubectlKubernetesService(provider=provider)
    return _kubernetes


__all__ = [
    "InMemoryKubernetesService",
    "KubectlKubernetesService",
    "KubernetesService",
    "billable_resources",
    "configure_kubernetes",
    "get_kubernetes",
    "in_cluster_server",
    "manifest_kinds",
    "matches_selector",
    "redacted_manifest",
]
