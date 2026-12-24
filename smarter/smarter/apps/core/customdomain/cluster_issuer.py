"""
The cert-manager ClusterIssuer of a custom domain, which issues the TLS certificates of the hosts on it.

Each resource that serves on a custom domain, e.g. an LLMClient on ``support.example.com``, has its own
Kubernetes ingress for its host, and cert-manager issues that host's own certificate: one certificate per
host, never a wildcard. cert-manager proves to Let's Encrypt that it controls the host with a DNS-01
challenge, a TXT record in the host's DNS zone. The platform's ClusterIssuer can only write to the platform's
own zone, so each custom domain has a ClusterIssuer of its own, which writes to the custom domain's zone.

The custom domain's verification creates it, once the domain is delegated to Smarter
(:func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`), and the domain is
verified once the issuer is Ready. Deleting the custom domain deletes it
(:func:`~smarter.apps.core.customdomain.tasks.delete_cluster_issuer.delete_cluster_issuer`). A resource's ingress
names it with :func:`cluster_issuer_name`.

It is a ClusterIssuer, not a namespaced Issuer, because cert-manager lets only a ClusterIssuer use its own
cloud credentials (``--issuer-ambient-credentials`` is off). Its name starts with the environment's
namespace, so that two environments in one cluster never share, or delete, each other's issuers.
"""

import os
from string import Template
from typing import Optional

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING])

CLUSTER_ISSUER_KIND = "clusterissuer"
"""The kind of the issuer, as kubectl names it."""

CLUSTER_ISSUER_TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "k8s", "cluster-issuer.yaml.tpl"
)

DEFAULT_AWS_REGION = "us-east-1"
"""The region of the issuer's Route53 client, when the platform has none: Route53 itself is global."""


def cluster_issuer_name(domain_name: str) -> str:
    """
    The name of a custom domain's ClusterIssuer, e.g. ``smarter-platform-prod-example.com``.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: The name: the environment's namespace, then the domain.
    """
    name = f"{smarter_settings.environment_namespace}-{domain_name}"
    return name


def account_key_secret_name() -> str:
    """
    The name of the secret that holds the ACME account key of the environment's custom domains.

    All of the environment's custom-domain issuers share one ACME account, so that deleting an issuer leaves no
    key behind. cert-manager keeps the secret in its own namespace.

    :returns: The name, e.g. ``smarter-platform-prod-custom-domains-acme-account``.
    """
    name = f"{smarter_settings.environment_namespace}-custom-domains-acme-account"
    return name


def cluster_issuer_manifest(domain_name: str, hosted_zone_id: str) -> str:
    """
    The manifest of a custom domain's ClusterIssuer.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :param hosted_zone_id: The id of the custom domain's DNS zone, e.g. an AWS Route53 hosted zone.
    :returns: The manifest, as YAML.
    """
    aws_region = smarter_settings.aws_region or DEFAULT_AWS_REGION
    values = {
        "name": cluster_issuer_name(domain_name),
        "app_name": smarter_settings.platform_name,
        "environment_namespace": smarter_settings.environment_namespace,
        "domain": domain_name,
        "email": f"no-reply@{smarter_settings.platform_root_domain}",
        "account_key_secret": account_key_secret_name(),
        "aws_region": aws_region,
        "hosted_zone_id": hosted_zone_id,
    }
    with open(CLUSTER_ISSUER_TEMPLATE_PATH, encoding="utf-8") as template_file:
        template = Template(template_file.read())
    manifest = template.substitute(values)
    return manifest


def apply_cluster_issuer(domain_name: str, hosted_zone_id: str) -> None:
    """
    Create, or update, a custom domain's ClusterIssuer.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :param hosted_zone_id: The id of the custom domain's DNS zone.
    :raises KubernetesServiceError: If the cluster rejects the manifest.
    """
    manifest = cluster_issuer_manifest(domain_name, hosted_zone_id)
    infrastructure.kubernetes.apply_manifest(manifest)
    logger.info("applied the ClusterIssuer of %s", domain_name)


def cluster_issuer_ready(domain_name: str) -> bool:
    """
    Whether a custom domain's ClusterIssuer exists, and is Ready, i.e. its ACME account is registered.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: True if its Ready condition is True.
    """
    name = cluster_issuer_name(domain_name)
    issuer: Optional[SmarterDictType] = infrastructure.kubernetes.get_resource(CLUSTER_ISSUER_KIND, name, None)
    if issuer is None:
        logger.info("the ClusterIssuer of %s does not exist", domain_name)
        return False
    status = issuer.get("status") or {}
    conditions = status.get("conditions") or []
    for condition in conditions:
        if condition.get("type") != "Ready":
            continue
        ready = str(condition.get("status")).lower() == "true"
        logger.info("the ClusterIssuer of %s is ready: %s", domain_name, ready)
        return ready
    logger.info("the ClusterIssuer of %s has no Ready condition yet", domain_name)
    return False


def delete_cluster_issuer_of(domain_name: str) -> bool:
    """
    Delete a custom domain's ClusterIssuer.

    One that does not exist counts as deleted.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: True if it was deleted, False if the cluster is unavailable, or refused.
    """
    name = cluster_issuer_name(domain_name)
    deleted = infrastructure.kubernetes.delete_resource(CLUSTER_ISSUER_KIND, name, None)
    logger.info("deleted the ClusterIssuer of %s: %s", domain_name, deleted)
    return deleted
