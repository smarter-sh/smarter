"""
The AWS cloud provider: the platform's account with Amazon Web Services, and everything that it uses there.

:class:`AWSProvider` authenticates with AWS once, and gives the resulting session to the services that need it:

- DNS, with Route53: :class:`~smarter.apps.core.infrastructure.providers.aws.dns.Route53DNSService`;
- TLS certificates, with Certificate Manager (ACM):
  :class:`~smarter.apps.core.infrastructure.providers.aws.certificates.ACMCertificateService`;
- private files, with S3: :class:`~smarter.apps.core.infrastructure.providers.aws.storage.S3StorageService`;
- the S3 buckets of other organizations, through roles in their accounts:
  :class:`~smarter.apps.core.infrastructure.providers.aws.remote_storage.S3RemoteStorageService`;
- the credentials, description, health and resources of the Kubernetes cluster, with EKS:
  :class:`~smarter.apps.core.infrastructure.providers.aws.helpers.eks.AWSEks`.

**How it works**

For example, the platform creates a DNS record in a pod on EKS:

1. ``infrastructure.dns`` returns the provider's :attr:`AWSProvider.dns`, which is created at this first use.
2. The DNS service reads :attr:`AWSProvider.ready`. The provider asks AWS's Security Token Service (STS) as whom it is
   authenticated, and AWS returns the IAM role of the pod. The answer is kept.
3. The service sends its request to Route53.

If AWS rejects the credentials, the provider is not ready, and the service raises
:class:`~smarter.apps.core.infrastructure.exceptions.InfrastructureNotReadyError` before it sends anything.

**Rules**

- **The unit tests cannot reach AWS**, because the credentials of the Smarter containers are real.
  :meth:`AWSProvider.require_live` refuses, unless a test passes ``allow_in_tests=True``.
- **No exception of the AWS SDK reaches the platform.** The services translate them.
"""

from typing import Optional

import boto3

from smarter.apps.core.infrastructure.cluster_health import ClusterHealth
from smarter.apps.core.infrastructure.const import (
    CloudProviders,
    KubernetesResourceTypes,
)
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureConfigurationError,
    SmarterInfrastructureError,
)
from smarter.apps.core.infrastructure.providers.base import CloudProvider
from smarter.apps.core.infrastructure.services.base import (
    DiscoveredResource,
    refuse_in_unit_tests,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .certificates import ACMCertificateService
from .dns import Route53DNSService
from .helpers.base import AWSBase
from .helpers.eks import AWSEks
from .remote_storage import S3RemoteStorageService
from .storage import S3StorageService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])


class AWSProvider(CloudProvider):
    """
    The platform's account with Amazon Web Services.

    An operator installs Smarter in an AWS account of their own, and Smarter creates DNS records, saves files and
    deploys workloads there on the operator's behalf. AWS bills the operator for them. An instance represents that
    account as seen with one set of credentials, which can be the IAM role of a pod, a profile on a developer's
    computer, or an access key pair. :class:`~smarter.apps.core.infrastructure.providers.aws.helpers.base.AWSBase` finds
    them.

    :func:`~smarter.apps.core.infrastructure.providers.get_provider` creates the instance when
    ``smarter_settings.platform_cloud_provider`` is ``aws``. Nothing is sent to AWS until something reads :attr:`ready`
    or uses a service, and each service is created when it is first used.

    Code that must use a part of AWS for which there is no service, such as the node groups of self-hosted LLMs, creates
    its own client from :attr:`session`.

    :param allow_in_tests: True to permit the provider to reach AWS in the unit tests, e.g. in a test with the tag
        :data:`~smarter.tests.runner.INFRASTRUCTURE`.
    """

    name = CloudProviders.AWS

    def __init__(self, allow_in_tests: bool = False, **kwargs):
        super().__init__(allow_in_tests=allow_in_tests, **kwargs)
        self._base: Optional[AWSBase] = None
        self._eks: Optional[AWSEks] = None
        self._dns: Optional[Route53DNSService] = None
        self._certificates: Optional[ACMCertificateService] = None
        self._storage: Optional[S3StorageService] = None
        self._remote_storage: Optional[S3RemoteStorageService] = None

    def require_live(self) -> None:
        """
        Refuse to reach AWS from the unit tests.

        :raises InfrastructureConfigurationError: In the unit tests, unless ``allow_in_tests`` is True.
        """
        refuse_in_unit_tests("AWS", self.allow_in_tests)

    @property
    def base(self) -> AWSBase:
        """
        The helper that authenticates with AWS, created when it is first used.

        :raises InfrastructureConfigurationError: In the unit tests, unless ``allow_in_tests`` is True.
        """
        self.require_live()
        if self._base is None:
            self._base = AWSBase()
        return self._base

    @property
    def session(self) -> Optional[boto3.Session]:
        """
        The authenticated boto3 session, for code that needs a client for a part of AWS that has no service here.

        It is None if no session could be established. For an example, see
        :class:`~smarter.apps.backoffice.llmhost.services.nodegroups.EKSNodeGroupBackend`.
        """
        return self.base.aws_session

    @property
    def eks(self) -> AWSEks:
        """
        The helper that describes the EKS cluster and creates its credentials, created when it is first used.

        :raises InfrastructureConfigurationError: In the unit tests, unless ``allow_in_tests`` is True.
        """
        self.require_live()
        if self._eks is None:
            self._eks = AWSEks()
        return self._eks

    @property
    def identity(self) -> Optional[SmarterDictType]:
        """
        The identity that AWS reports for the platform's credentials, or None if they are not accepted.

        It is also None in the unit tests, unless ``allow_in_tests`` is True. See
        :attr:`~smarter.apps.core.infrastructure.providers.aws.helpers.base.AWSBase.identity` for its contents.
        """
        try:
            return self.base.identity
        except InfrastructureConfigurationError:
            return None

    @property
    def ready(self) -> bool:
        """
        Whether AWS accepts the platform's credentials.

        The first check asks AWS's Security Token Service (STS), and a successful answer is kept. The result is recorded
        with :meth:`authentication_state`, which sends a signal when it changes. The value is always False in the unit
        tests, unless ``allow_in_tests`` is True.
        """
        try:
            self.require_live()
        except InfrastructureConfigurationError:
            return False
        try:
            identity = self.base.identity
        # pylint: disable=broad-except
        except Exception as e:
            return self.authentication_state(None, error=str(e))
        return self.authentication_state(identity, error="could not fetch the AWS identity")

    @property
    def account_id(self) -> Optional[str]:
        """
        The number of the platform's AWS account, or None if the provider is not authenticated.

        For example, ``123456789012``.
        """
        identity = self.identity
        return identity.get("Account") if isinstance(identity, dict) else None

    @property
    def sdk_version(self) -> str:
        """The version of boto3, the AWS SDK for Python."""
        return boto3.__version__

    @property
    def dns(self) -> Route53DNSService:
        """Route53, as the platform's DNS service, created when it is first used."""
        if self._dns is None:
            self._dns = Route53DNSService(self)
        return self._dns

    @property
    def certificates(self) -> ACMCertificateService:
        """
        Certificate Manager (ACM), as the platform's certificate service, created when it is first used.

        It creates its validation records in :attr:`dns`.
        """
        if self._certificates is None:
            self._certificates = ACMCertificateService(self, self.dns)
        return self._certificates

    @property
    def storage(self) -> S3StorageService:
        """S3, as the platform's private file storage, created when it is first used."""
        if self._storage is None:
            self._storage = S3StorageService(self)
        return self._storage

    @property
    def remote_storage(self) -> S3RemoteStorageService:
        """The access to other organizations' S3 buckets, created when it is first used."""
        if self._remote_storage is None:
            self._remote_storage = S3RemoteStorageService(self)
        return self._remote_storage

    def update_kubeconfig(self) -> bool:
        """
        Write the kubeconfig file of the EKS cluster, with which kubectl finds the cluster and authenticates.

        :returns: True if the file was written. False if AWS is not ready, the name of the cluster is not configured, or
            the AWS command failed.
        """
        if not self.ready:
            logger.warning(
                "AWS is not ready, so the kubeconfig cannot be updated.",
            )
            return False
        return self.eks.update_kubeconfig()

    def get_kubernetes_token(self) -> Optional[tuple[str, float]]:
        """
        Create a token for the EKS cluster, which spares kubectl from running ``aws eks get-token`` each time.

        A failure is logged and not raised, because kubectl still works without the token, only more slowly.

        :returns: The token, and the time at which it expires, as :func:`time.time` expresses it. None if AWS is not
            ready or the token could not be created.
        """
        if not self.ready:
            return None
        try:
            return self.eks.get_token()
        # pylint: disable=broad-except
        except Exception as e:
            # kubectl falls back to the kubeconfig's aws eks get-token, which is slower but works.
            logger.warning("could not create an EKS token: %s", e)
            return None

    def get_kubernetes_cluster_info(self) -> SmarterDictType:
        """
        Describe the EKS cluster, for the ``smarter status`` command.

        :returns: A dict with the keys ``health``, ``platformVersion``, ``status`` and ``version``.
        :raises InfrastructureNotReadyError: If AWS is not ready, or the name of the cluster is not configured.
        :raises SmarterInfrastructureError: If EKS cannot describe the cluster.
        """
        self.require_ready()
        with self.operation("get_kubernetes_cluster_info"):
            return self.eks.get_kubernetes_info()

    def get_kubernetes_cluster_health(self) -> ClusterHealth:
        """
        Describe the health of the EKS cluster: its control plane, node groups, add-ons and insights.

        :meth:`~smarter.apps.core.infrastructure.providers.aws.helpers.eks.AWSEks.get_cluster_health` reads them. This
        method translates its errors, so that the caller does not have to handle an exception of the AWS SDK. It only
        reads.

        :returns: The health of the cluster. A part that could not be read is named in its ``errors``.
        :raises InfrastructureNotReadyError: If AWS is not ready, or the name of the cluster is not configured.
        :raises SmarterInfrastructureError: If the cluster itself cannot be described.
        """
        self.require_ready()
        with self.operation("get_kubernetes_cluster_health"):
            return self.eks.get_cluster_health()

    def get_kubernetes_cluster_resources(self) -> dict[str, list[DiscoveredResource]]:
        """
        Return the EKS cluster, its add-ons and its managed node groups, for the inventory.

        Only the cluster is billable, by the hour. A node group is not billed itself: AWS bills for its nodes, which the
        inventory finds in the cluster.

        :returns: The resources, by type. The dict is empty if AWS is not ready or the cluster cannot be described, in
            which case the inventory leaves the ledger unchanged.
        """
        if not self.ready:
            return {}
        try:
            with self.operation("get_kubernetes_cluster_resources"):
                resources = self.eks.get_cluster_resources()
        except SmarterInfrastructureError as e:
            logger.warning(
                "could not describe the EKS cluster's resources: %s",
                e,
            )
            return {}
        sources = (
            (KubernetesResourceTypes.CLUSTER, "cluster", True),
            (KubernetesResourceTypes.ADDON, "addons", False),
            (KubernetesResourceTypes.NODEGROUP, "nodegroups", False),
        )
        discovered: dict[str, list[DiscoveredResource]] = {}
        for resource_type, key, billable in sources:
            found = []
            for item in resources[key]:
                if not item["name"]:
                    continue
                found.append(DiscoveredResource(str(resource_type), item["name"], item["arn"], billable))
            discovered[str(resource_type)] = found
        return discovered


__all__ = ["AWSProvider"]
