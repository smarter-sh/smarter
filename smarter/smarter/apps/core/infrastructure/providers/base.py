"""
The base class of the cloud providers: what a cloud must be able to do for Smarter to run on it.

Smarter needs five things from a cloud: DNS, TLS certificates, private file storage, access to the storage of other
organizations, and a Kubernetes cluster. :class:`CloudProvider` defines them, without reference to any particular cloud.
A subclass implements them with the products of one company, e.g. Route53, Certificate Manager, S3 and EKS of Amazon Web
Services.

The Kubernetes service itself is the same everywhere. A provider contributes only the credentials of the cluster, a
description of the cluster, its health, and the list of its cloud resources.

**How to add a cloud**, e.g. Azure:

1. Add a package, ``smarter.apps.core.infrastructure.providers.azure``, that contains a subclass of
   :class:`CloudProvider`, and its implementations of
   :class:`~smarter.apps.core.infrastructure.services.dns.DNSService`,
   :class:`~smarter.apps.core.infrastructure.services.certificates.CertificateService`,
   :class:`~smarter.apps.core.infrastructure.services.storage.StorageService` and
   :class:`~smarter.apps.core.infrastructure.services.remote_storage.RemoteStorageService`. Each needs only the
   primitives, the abstract methods whose names begin with an underscore.
2. Register it in :mod:`smarter.apps.core.infrastructure.providers`, under its name in
   :class:`~smarter.apps.core.infrastructure.const.CloudProviders`.
3. Set ``SMARTER_PLATFORM_CLOUD_PROVIDER=azure``.

The rest of the platform does not change.
"""

from abc import abstractmethod
from typing import Optional

from smarter.apps.core.infrastructure.cluster_health import ClusterHealth, HealthIssue
from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.services.base import (
    DiscoveredResource,
    InfrastructureService,
)
from smarter.apps.core.infrastructure.services.certificates import CertificateService
from smarter.apps.core.infrastructure.services.dns import DNSService
from smarter.apps.core.infrastructure.services.remote_storage import (
    RemoteStorageService,
)
from smarter.apps.core.infrastructure.services.storage import StorageService
from smarter.apps.core.infrastructure.signals import (
    infrastructure_authenticated,
    infrastructure_authentication_failed,
)
from smarter.lib.typing import SmarterDictType


class CloudProvider(InfrastructureService):
    """
    The company from which the platform rents its infrastructure, such as Amazon Web Services.

    An instance corresponds to the platform's account with that company. It authenticates with the platform's
    credentials, reports the identity that they represent (:attr:`identity`), and gives access to what the platform uses
    there:

    - :attr:`dns`: the host names of the platform and of its customers;
    - :attr:`certificates`: TLS certificates for them;
    - :attr:`storage`: private files, such as a user's data export;
    - :attr:`remote_storage`: the files that another organization keeps in its own account and permits Smarter to read;
    - the Kubernetes cluster: its credentials, description, health and cloud resources, from the methods whose names
      contain ``kube``.

    It is a cloud provider, and not the provider of a language model. The ``Provider`` of a SAM manifest, such as
    OpenAI, is unrelated to it.

    :func:`~smarter.apps.core.infrastructure.providers.get_provider` creates one instance for each Python process. The
    platform obtains the services from :data:`smarter.apps.core.infrastructure.services.infrastructure`, which delegates
    to that instance.

    A subclass sets :attr:`name`, and implements the abstract members. The members that have an implementation here
    describe a cloud that offers nothing for them: no token, no cluster resources, and a health that contains only the
    control plane.

    :param allow_in_tests: True to permit the provider to reach its cloud in the unit tests, e.g. in a test with the tag
        :data:`~smarter.tests.runner.INFRASTRUCTURE`.
    """

    name: str = "cloud"
    """The provider's name, see :class:`~smarter.apps.core.infrastructure.const.CloudProviders`."""

    service_name = InfrastructureServiceNames.PROVIDER

    def __init__(self, allow_in_tests: bool = False, **kwargs):
        super().__init__(provider_name=self.name, **kwargs)
        self.allow_in_tests = allow_in_tests
        self._authenticated: Optional[bool] = None

    def authentication_state(self, identity: Optional[SmarterDictType], error: Optional[str] = None) -> bool:
        """
        Record whether the provider is authenticated with its cloud, and send a signal if that has changed.

        The signal is :data:`~smarter.apps.core.infrastructure.signals.infrastructure_authenticated` or
        :data:`~smarter.apps.core.infrastructure.signals.infrastructure_authentication_failed`. A check that confirms
        the previous state sends nothing.

        :param identity: The identity that the cloud reported, or None if the provider is not authenticated.
        :param error: The reason that it is not authenticated, or None.
        :returns: Whether the provider is authenticated.
        """
        authenticated = isinstance(identity, dict)
        if authenticated != self._authenticated:
            if authenticated:
                self.send(infrastructure_authenticated, identity=identity)
            else:
                self.send(infrastructure_authentication_failed, error=error or "not authenticated")
        self._authenticated = authenticated
        return authenticated

    @property
    @abstractmethod
    def identity(self) -> Optional[SmarterDictType]:
        """
        The identity as which the platform is authenticated with the cloud, or None if it is not authenticated.

        The keys of the dict depend on the cloud. AWS returns the account, the user or role, and its ARN.
        """

    @property
    def account_id(self) -> Optional[str]:
        """
        The id of the platform's account with the cloud, or None if the provider is not authenticated or has no such id.

        For example, it is shown to the operator of a FileLibraryPlugin, whose role must trust this account.
        """
        return None

    @property
    @abstractmethod
    def sdk_version(self) -> str:
        """The version of the cloud's Python SDK, which ``smarter version`` reports."""

    @property
    @abstractmethod
    def dns(self) -> DNSService:
        """The DNS service of the cloud, in which the platform creates its zones and records."""

    @property
    @abstractmethod
    def certificates(self) -> CertificateService:
        """The service of the cloud that issues TLS certificates."""

    @property
    @abstractmethod
    def storage(self) -> StorageService:
        """The private file storage of the platform in the cloud."""

    @property
    @abstractmethod
    def remote_storage(self) -> RemoteStorageService:
        """The access to files that other organizations keep in their own accounts with the cloud."""

    @abstractmethod
    def update_kubeconfig(self) -> bool:
        """
        Write the kubeconfig file with which kubectl finds the platform's cluster and authenticates with it.

        :returns: True if the file was written.
        """

    def get_kubernetes_token(self) -> Optional[tuple[str, float]]:
        """
        Return a token for the platform's Kubernetes cluster, so that kubectl does not have to obtain one itself.

        The kubeconfig of a managed cluster usually runs a command for that purpose, e.g. ``aws eks get-token``, which
        takes seconds each time that kubectl runs. A provider that can create a token directly returns one, which is
        then reused until it expires.

        :returns: The token, and the time at which it expires, as :func:`time.time` expresses it. None makes kubectl use
            the credentials of its kubeconfig. This implementation returns None.
        """
        return None

    @abstractmethod
    def get_kubernetes_cluster_info(self) -> SmarterDictType:
        """
        Describe the platform's Kubernetes cluster, for the ``smarter status`` command.

        :returns: A dict with the keys ``health``, ``platformVersion``, ``status`` and ``version``.
        :raises InfrastructureNotReadyError: If the provider is not ready.
        """

    def get_kubernetes_cluster_health(self) -> ClusterHealth:
        """
        Describe the health of the platform's Kubernetes cluster, as the cloud reports it.

        The MCPServer's staff-only ``eks_status`` tool returns it. This implementation includes only the control plane,
        from :meth:`get_kubernetes_cluster_info`. A provider that knows more, such as
        :class:`~smarter.apps.core.infrastructure.providers.aws.AWSProvider`, overrides it to add the node groups, the
        add-ons and the recommendations.

        :returns: The health of the cluster.
        :raises InfrastructureNotReadyError: If the provider is not ready.
        """
        info = self.get_kubernetes_cluster_info()
        health = info.get("health") or {}
        issues = []
        for issue in health.get("issues") or []:
            if not isinstance(issue, dict):
                continue
            code = str(issue.get("code", ""))
            message = str(issue.get("message", ""))
            issues.append(HealthIssue(code=code, message=message))
        return ClusterHealth(
            status=str(info.get("status") or ""),
            version=str(info.get("version") or ""),
            platform_version=str(info.get("platformVersion") or ""),
            issues=tuple(issues),
        )

    def get_kubernetes_cluster_resources(self) -> dict[str, list[DiscoveredResource]]:
        """
        Return the cloud resources that make up the platform's Kubernetes cluster, for the inventory.

        They include the cluster itself, its add-ons and its node groups. An operator creates them with a tool such as
        Terraform, so no signal of the platform records them in the ledger.

        :returns: The resources, by type, e.g. ``kubernetes.cluster``. A type that could not be listed is absent, so
            that the inventory does not record its resources as destroyed. This implementation returns an empty dict.
        """
        return {}


__all__ = ["CloudProvider"]
