"""
The infrastructure services: the ``infrastructure`` object, through which the platform uses its infrastructure.

The rest of the platform imports :data:`infrastructure` from this package, and calls a service through one of its
properties. The caller does not know which cloud provider implements the service, so the same code runs on every cloud.

**What it provides**

- ``dns``: zones and records (:class:`~.dns.DNSService`), implemented by the cloud provider, e.g. AWS Route53.
- ``certificates``: TLS certificates (:class:`~.certificates.CertificateService`), implemented by the cloud provider,
  e.g. AWS Certificate Manager.
- ``storage``: private object storage (:class:`~.storage.StorageService`), implemented by the cloud provider, e.g. AWS
  S3.
- ``remote_storage``: an operator's own storage (:class:`~.remote_storage.RemoteStorageService`), read through a role in
  the operator's account, e.g. the S3 bucket of a FileLibraryPlugin.
- ``kubernetes``: the cluster (:class:`~.kubernetes.KubernetesService`), implemented with kubectl. The cloud provider
  supplies the credentials.
- ``email``: outgoing email (:class:`~.email.EmailService`), sent with SMTP or, on AWS, with Simple Email Service.
- ``slack``: messages to Slack (:class:`~.slack.SlackService`), implemented with the Slack Web API.
- ``logs``: the pod logs (:class:`~.logs.LogService`), read from Loki.
- ``provider``: the :class:`~smarter.apps.core.infrastructure.providers.base.CloudProvider` that
  ``smarter_settings.platform_cloud_provider`` selects.

:func:`is_taskable` returns whether a Celery task can change DNS records and ingresses on this platform.

**How it works**

.. code-block:: python

    from smarter.apps.core.infrastructure.services import infrastructure

    zone, created = infrastructure.dns.get_or_create_zone("example.com")
    infrastructure.kubernetes.apply_manifest(manifest)
    infrastructure.email.send_email(subject="Hello", body="...", to="user@example.com")
    url = infrastructure.storage.presigned_url("data-exports/42/export.zip", expires_in=86400)
    infrastructure.slack.post_message("smarter", "*Hello*")

Each property resolves its service when it is read, not when this package is imported. Importing the platform therefore
never opens a network connection, and a test can replace a service at any time.

**Testing**

A test replaces the services with implementations in memory, using
:func:`~smarter.apps.core.infrastructure.providers.configure_provider` for those of the cloud provider, and
:func:`~.kubernetes.configure_kubernetes`, :func:`~.email.configure_email`, :func:`~.slack.configure_slack` and
:func:`~.logs.configure_logs` for the others. It can also patch :data:`infrastructure` in the module that uses it, e.g.
``patch("smarter.apps.core.customdomain.tasks.verify_custom_domain.infrastructure")``.
"""

from typing import TYPE_CHECKING

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import InfrastructureService, refuse_in_unit_tests
from .certificates import Certificate, CertificateService
from .dns import DNSRecord, DNSService, DNSZone
from .email import (
    EmailAttachment,
    EmailService,
    InMemoryEmailService,
    SMTPEmailService,
    configure_email,
    get_email,
)
from .kubernetes import (
    InMemoryKubernetesService,
    KubectlKubernetesService,
    KubernetesService,
    configure_kubernetes,
    get_kubernetes,
)
from .logs import (
    InMemoryLogService,
    LogLine,
    LogQuery,
    LogService,
    LokiLogService,
    configure_logs,
    get_logs,
)
from .remote_storage import (
    MAX_DOWNLOAD_URL_SECONDS,
    RemoteBucket,
    RemoteCdn,
    RemoteFile,
    RemoteStorageService,
)
from .slack import (
    InMemorySlackService,
    SlackMessage,
    SlackService,
    SlackWebApiService,
    configure_slack,
    get_slack,
)
from .storage import MAX_PRESIGNED_URL_SECONDS, StorageService

if TYPE_CHECKING:
    from ..providers.base import CloudProvider


class InfrastructureServices:
    """
    The entry point to the infrastructure services, which has one property for each service.

    The module creates the only instance, :data:`infrastructure`, which the entire platform uses. The object has no
    state. Each property delegates to the current cloud provider, or to a function such as
    :func:`~.kubernetes.get_kubernetes`, both of which create their service once and then return the same one. A service
    that a test configures is therefore returned immediately, even to code that has already imported
    :data:`infrastructure`.
    """

    @property
    def provider(self) -> "CloudProvider":
        """The provider that ``smarter_settings.platform_cloud_provider`` selects, or the one that a test configured."""
        # pylint: disable=import-outside-toplevel
        from ..providers import get_provider

        return get_provider()

    @property
    def ready(self) -> bool:
        """Whether the cloud provider is authenticated."""
        return self.provider.ready

    @property
    def dns(self) -> DNSService:
        """The cloud provider's DNS."""
        return self.provider.dns

    @property
    def certificates(self) -> CertificateService:
        """The cloud provider's TLS certificates."""
        return self.provider.certificates

    @property
    def storage(self) -> StorageService:
        """The cloud provider's private object storage."""
        return self.provider.storage

    @property
    def remote_storage(self) -> RemoteStorageService:
        """The cloud provider's access to an operator's own storage."""
        return self.provider.remote_storage

    @property
    def kubernetes(self) -> KubernetesService:
        """The platform's Kubernetes cluster."""
        return get_kubernetes()

    @property
    def email(self) -> EmailService:
        """The platform's outgoing email."""
        return get_email()

    @property
    def slack(self) -> SlackService:
        """The platform's messages to Slack."""
        return get_slack()

    @property
    def logs(self) -> LogService:
        """The platform's pod logs, from the log store."""
        return get_logs()


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

infrastructure = InfrastructureServices()
"""The only instance of :class:`InfrastructureServices`, through which the platform uses its infrastructure."""


def is_taskable() -> bool:
    """
    Return whether the cloud provider and its DNS service are both ready, so that a Celery task may use them.

    The tasks that change DNS records, ingresses or certificate issuers, such as those of LLMClients and custom domains,
    call it first, and do nothing if it returns False, e.g. in an environment without cloud credentials. The TLS
    certificates of the hosts come from cert-manager, in the cluster, so the cloud's certificate service is not checked.

    :returns: True if the provider and its DNS service are both ready.
    """
    if not infrastructure.ready:
        logger.info("the cloud provider is not ready. Request is not taskable.")
        return False
    if not infrastructure.dns.ready:
        logger.info("the DNS service is not ready. Request is not taskable.")
        return False
    return True


__all__ = [
    "Certificate",
    "CertificateService",
    "DNSRecord",
    "DNSService",
    "DNSZone",
    "EmailAttachment",
    "EmailService",
    "InMemoryEmailService",
    "InMemoryKubernetesService",
    "InMemoryLogService",
    "InMemorySlackService",
    "InfrastructureService",
    "InfrastructureServices",
    "KubectlKubernetesService",
    "KubernetesService",
    "LogLine",
    "LogQuery",
    "LogService",
    "LokiLogService",
    "MAX_DOWNLOAD_URL_SECONDS",
    "MAX_PRESIGNED_URL_SECONDS",
    "RemoteBucket",
    "RemoteCdn",
    "RemoteFile",
    "RemoteStorageService",
    "SMTPEmailService",
    "SlackMessage",
    "SlackService",
    "SlackWebApiService",
    "StorageService",
    "configure_email",
    "configure_kubernetes",
    "configure_logs",
    "configure_slack",
    "get_email",
    "get_kubernetes",
    "get_logs",
    "get_slack",
    "is_taskable",
    "infrastructure",
    "refuse_in_unit_tests",
]
