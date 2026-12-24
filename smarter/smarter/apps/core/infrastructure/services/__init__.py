"""
The infrastructure service layer: the platform's only way to reach its infrastructure.

:data:`infrastructure` gives the platform each service, whichever cloud provider implements it:

.. code-block:: python

    from smarter.apps.core.infrastructure.services import infrastructure

    zone, created = infrastructure.dns.get_or_create_zone("example.com")
    certificate_id, _ = infrastructure.certificates.get_or_create_certificate("example.com")
    infrastructure.kubernetes.apply_manifest(manifest)
    infrastructure.email.send_email(subject="Hello", body="...", to="user@example.com")
    url = infrastructure.storage.presigned_url("data-exports/42/export.zip", expires_in=86400)
    infrastructure.slack.post_message("smarter", "*Hello*")

- ``dns``: :class:`~.dns.DNSService`, implemented by the cloud provider, e.g. AWS Route53.
- ``certificates``: :class:`~.certificates.CertificateService`, implemented by the cloud
  provider, e.g. AWS Certificate Manager.
- ``storage``: :class:`~.storage.StorageService`, private object storage, implemented by the
  cloud provider, e.g. AWS S3.
- ``remote_storage``: :class:`~.remote_storage.RemoteStorageService`, an operator's own storage,
  read through a role in the operator's account, e.g. a FileLibraryPlugin's S3 bucket.
- ``kubernetes``: :class:`~.kubernetes.KubernetesService`, implemented with kubectl, and the
  cloud provider's kubeconfig.
- ``email``: :class:`~.email.EmailService`, implemented with SMTP.
- ``slack``: :class:`~.slack.SlackService`, implemented with the Slack Web API.
- ``logs``: :class:`~.logs.LogService`, the pod logs, implemented with Loki.
- ``provider``: the :class:`~smarter.apps.core.infrastructure.providers.base.CloudProvider` of
  ``smarter_settings.platform_cloud_provider``.

Each service is resolved when it is used, not when this module is imported, so that tests can
replace it, with :func:`~smarter.apps.core.infrastructure.providers.configure_provider`,
:func:`~.kubernetes.configure_kubernetes`, :func:`~.email.configure_email`,
:func:`~.slack.configure_slack` and :func:`~.logs.configure_logs`, and so that
importing the platform never reaches the network.

Tests of code that uses :data:`infrastructure` can also patch it where it is used, e.g.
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
    """The platform's infrastructure services.

    Use the :data:`infrastructure` instance.
    """

    @property
    def provider(self) -> "CloudProvider":
        """The cloud provider, ``smarter_settings.platform_cloud_provider``, unless one is configured."""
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
"""The platform's infrastructure services."""


def is_taskable() -> bool:
    """
    Whether the cloud provider and its DNS service are both ready, so a task may use them.

    The Celery tasks that change DNS records, ingresses or certificate issuers, e.g. those of LLMClients and custom
    domains, call it first, and do nothing when it is False, e.g. in an environment without cloud credentials. Their
    TLS certificates come from cert-manager, in the cluster, not from the cloud's certificate service.

    :returns: True if the provider and DNS are both ready.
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
