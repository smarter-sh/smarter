"""
The constants of the infrastructure app: the names that its services, signals and ledger share.

The enumerations define the values that identify a cloud provider, an infrastructure service, the status of a
certificate and the type of a Kubernetes resource. Those values are stored in the ledger and written to the logs, so a
changed value no longer matches the existing rows.

The module also defines the app's URL namespace, the Kubernetes kinds that are billed for, the default TTL of a DNS
record, and the prefix of the names of the app's Celery tasks.
"""

import os

from django.utils.translation import gettext_noop

from smarter.common.enum import SmarterEnumAbstract

namespace = "infrastructure"
presentation_app_name = gettext_noop("Infrastructure")

HERE = os.path.abspath(os.path.dirname(__file__))


class CloudProviders(str, SmarterEnumAbstract):
    """
    The cloud providers that Smarter's infrastructure services can run on.

    ``smarter_settings.platform_cloud_provider`` contains one of the values, and
    :func:`~smarter.apps.core.infrastructure.providers.get_provider` returns the provider that is registered under it.

    - ``aws``: Amazon Web Services, the default, and the only cloud that is implemented.
    - ``memory``: a provider that keeps everything in memory, for tests and local development without a cloud account.
    - ``azure``, ``gcp`` and ``digitalocean``: reserved. Selecting one raises
      :class:`~smarter.apps.core.infrastructure.exceptions.InfrastructureConfigurationError`.

    A new provider is a new package in :mod:`smarter.apps.core.infrastructure.providers`, registered with
    :func:`~smarter.apps.core.infrastructure.providers.register_provider`. The platform itself does not change.
    """

    AWS = "aws"
    AZURE = "azure"
    GCP = "gcp"
    DIGITALOCEAN = "digitalocean"
    MEMORY = "memory"
    """An in-memory provider, for tests and local development without a cloud account."""


class InfrastructureServiceNames(str, SmarterEnumAbstract):
    """
    The names that identify the infrastructure services in signals, logs and the ledger.

    Each service class sets one of them as its ``service_name``, and every signal that the service sends has it as the
    ``service`` argument. In a log message it follows the provider's name, e.g. ``[aws.dns]``. All but ``provider``, the
    cloud provider itself, are also the names of the properties of
    :data:`~smarter.apps.core.infrastructure.services.infrastructure`.
    """

    PROVIDER = "provider"
    DNS = "dns"
    CERTIFICATES = "certificates"
    KUBERNETES = "kubernetes"
    EMAIL = "email"
    SLACK = "slack"
    LOGS = "logs"
    STORAGE = "storage"
    REMOTE_STORAGE = "remote_storage"


class CertificateStatus(str, SmarterEnumAbstract):
    """
    The status of a TLS certificate, in any provider's certificate service.

    The names are those of AWS Certificate Manager. A provider that uses other names must translate them.

    - ``PENDING_VALIDATION``: the certificate was requested, and the provider is waiting for the DNS records that prove
      control of the domain.
    - ``ISSUED``: the domain is validated, and the certificate can be used.
    - ``VALIDATION_TIMED_OUT`` and ``FAILED``: the certificate was not issued, and must be requested again.
    - ``INACTIVE``, ``EXPIRED`` and ``REVOKED``: the certificate can no longer be used.
    """

    PENDING_VALIDATION = "PENDING_VALIDATION"
    ISSUED = "ISSUED"
    INACTIVE = "INACTIVE"
    EXPIRED = "EXPIRED"
    VALIDATION_TIMED_OUT = "VALIDATION_TIMED_OUT"
    REVOKED = "REVOKED"
    FAILED = "FAILED"


class KubernetesResourceTypes(str, SmarterEnumAbstract):
    """
    The resource types of the Kubernetes cluster that the inventory discovers, as the ledger records them.

    :mod:`smarter.apps.core.infrastructure.services.inventory` reads the resources from two sources. The cloud provider
    describes the cluster, its add-ons and its node groups. The Kubernetes API lists the others.

    The cluster is shared by several environments. Apart from the cluster, its add-ons, node groups and nodes, only the
    resources of the environment's own namespace, ``smarter_settings.environment_namespace``, are therefore discovered.
    """

    CLUSTER = "kubernetes.cluster"
    """The managed Kubernetes cluster, e.g. AWS EKS, which is billed by the hour."""
    ADDON = "kubernetes.addon"
    """A managed add-on of the cluster, e.g. the VPC CNI, CoreDNS, or the EBS CSI driver."""
    NODEGROUP = "kubernetes.nodegroup"
    """A managed group of identical nodes.

    Its nodes are billed, not the group.
    """
    NODE = "kubernetes.node"
    """A compute node, e.g. an EC2 instance."""
    PERSISTENT_VOLUME = "kubernetes.persistentvolume"
    """A block storage volume, e.g. an EBS volume, bound to a claim in the environment's namespace."""
    LOAD_BALANCER = "kubernetes.loadbalancer"
    """A Service of type LoadBalancer of the environment's namespace, which provisions a cloud load balancer."""
    INGRESS = "kubernetes.ingress"
    """An Ingress of the environment's namespace."""
    CERTIFICATE = "kubernetes.certificate"
    """A cert-manager Certificate, i.e. an ssl/tls certificate, of the environment's namespace."""


BILLABLE_KUBERNETES_KINDS = ("persistentvolumeclaim",)
"""
Kubernetes kinds that provision a billable cloud resource of their own, e.g. a block storage volume.

A Service of type LoadBalancer, which provisions a cloud load balancer, and a StatefulSet with
volumeClaimTemplates, which provisions volumes, are billable too. See
:func:`smarter.apps.core.infrastructure.services.kubernetes.billable_resources`.
"""

DEFAULT_DNS_RECORD_TTL = 600
"""
The time for which a resolver may cache a DNS record that the platform creates, in seconds.

A changed record can therefore take ten minutes to reach everybody. A caller can give another value.
"""

TASK_NAME_PREFIX = "smarter.apps.infrastructure.tasks"
"""
The start of every infrastructure task's Celery name, e.g. ``smarter.apps.infrastructure.tasks.sync_infrastructure_inventory``.

Each task names itself with it, so that it keeps the name it had when Celery named it after its module, before the app
moved into ``smarter.apps.core``: Celery Beat's schedule and the messages already waiting in Redis use that name.
"""
