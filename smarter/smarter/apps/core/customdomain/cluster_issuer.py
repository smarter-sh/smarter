"""
TLS certificates for custom domains: the cert-manager ClusterIssuer that each custom domain has.

Each resource that serves on a custom domain, such as an LLMClient on ``support.example.com``, has its own Kubernetes
ingress, and cert-manager issues a certificate for that ingress's host. Before Let's Encrypt signs a certificate,
cert-manager must prove that it controls the host, with a DNS-01 challenge: a TXT record in the host's DNS zone. The
platform's own ClusterIssuer can write only to the platform's zone. Each custom domain therefore has a ClusterIssuer
of its own, which writes to the custom domain's zone.

**What it provides**

- **Names**: :func:`cluster_issuer_name` returns the name that an ingress refers to, and
  :func:`account_key_secret_name` the name of the Kubernetes secret that holds the ACME account key.
- **Creation**: :func:`cluster_issuer_manifest` renders ``k8s/cluster-issuer.yaml.tpl``, and
  :func:`apply_cluster_issuer` applies the result to the cluster.
- **Status**: :func:`cluster_issuer_ready` returns whether the issuer can issue certificates.
- **Deletion**: :func:`delete_cluster_issuer_of` deletes the issuer.

**How it works**

For example, a customer registers ``example.com``:

1. The customer delegates the domain to Smarter's name servers.
   :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain` detects the delegation, and
   calls :func:`apply_cluster_issuer`.
2. The task marks the domain Verified once :func:`cluster_issuer_ready` returns True.
3. An LLMClient is deployed on ``support.example.com``. Its ingress names the issuer that :func:`cluster_issuer_name`
   returns, and cert-manager issues the certificate of that host.
4. The customer deletes the custom domain, and
   :func:`~smarter.apps.core.customdomain.tasks.delete_cluster_issuer.delete_cluster_issuer` deletes the issuer.

**Rules**

- Each host has a certificate of its own. Smarter never requests a wildcard certificate.
- The issuer is a ClusterIssuer rather than a namespaced Issuer, because cert-manager lets only a ClusterIssuer use
  its own cloud credentials (``--issuer-ambient-credentials`` is off).
- The issuer's name begins with the environment's namespace, so two environments in one cluster never share, or
  delete, each other's issuers.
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
"""The Kubernetes resource type of the issuer, as it is passed to ``kubectl``, e.g. ``kubectl get clusterissuer``."""

CLUSTER_ISSUER_TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "k8s", "cluster-issuer.yaml.tpl"
)

DEFAULT_AWS_REGION = "us-east-1"
"""
The AWS region of the issuer's Route53 client, if ``smarter_settings.aws_region`` is not set.

The client requires a region, but Route53 is a global service, so the choice does not affect where the DNS records are
stored.
"""


def cluster_issuer_name(domain_name: str) -> str:
    """
    Return the name of a custom domain's ClusterIssuer, e.g. ``smarter-platform-prod-example.com``.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: The environment's namespace, a hyphen, and the domain.
    """
    name = f"{smarter_settings.environment_namespace}-{domain_name}"
    return name


def account_key_secret_name() -> str:
    """
    Return the name of the Kubernetes secret that holds the ACME account key of the environment's custom domains.

    All of the environment's custom domain issuers share one ACME account, so deleting an issuer leaves no unused key
    behind. cert-manager stores the secret in its own namespace.

    :returns: The name, e.g. ``smarter-platform-prod-custom-domains-acme-account``.
    """
    name = f"{smarter_settings.environment_namespace}-custom-domains-acme-account"
    return name


def cluster_issuer_manifest(domain_name: str, hosted_zone_id: str) -> str:
    """
    Render the Kubernetes manifest of a custom domain's ClusterIssuer from ``k8s/cluster-issuer.yaml.tpl``.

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
    Create or update a custom domain's ClusterIssuer in the Kubernetes cluster.

    The operation is idempotent. If the cluster is unavailable, nothing is applied and no exception is raised, so the
    caller must check :func:`cluster_issuer_ready`.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :param hosted_zone_id: The id of the custom domain's DNS zone.
    :raises KubernetesServiceError: If the cluster rejects the manifest.
    """
    manifest = cluster_issuer_manifest(domain_name, hosted_zone_id)
    infrastructure.kubernetes.apply_manifest(manifest)
    logger.info("applied the ClusterIssuer of %s", domain_name)


def cluster_issuer_ready(domain_name: str) -> bool:
    """
    Return whether a custom domain's ClusterIssuer can issue certificates.

    An issuer is ready when cert-manager has registered its ACME account, and set its ``Ready`` condition to ``True``.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: True if the issuer is ready. False if it does not exist, has no ``Ready`` condition yet, or the cluster
        is unavailable.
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
    Delete a custom domain's ClusterIssuer from the Kubernetes cluster.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: True if the issuer was deleted or did not exist, or False if the cluster is unavailable or refused the
        request.
    """
    name = cluster_issuer_name(domain_name)
    deleted = infrastructure.kubernetes.delete_resource(CLUSTER_ISSUER_KIND, name, None)
    logger.info("deleted the ClusterIssuer of %s: %s", domain_name, deleted)
    return deleted
