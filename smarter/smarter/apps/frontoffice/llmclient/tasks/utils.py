"""
The DNS records and Kubernetes ingresses of LLMClients' hosts, which the deployment tasks create and delete.

An ingress routes the requests for a host to the platform's api, and makes cert-manager issue the host's TLS
certificate. :func:`apply_ingress_manifest` creates it from a template. It is used to deploy an LLMClient on its default
host and on its custom host, to deploy a Proxy on its custom host
(:mod:`smarter.apps.backoffice.proxy.tasks.custom_host`), and to update existing ingresses
(:mod:`smarter.apps.frontoffice.llmclient.tasks.retarget_ingresses`).

:func:`delete_custom_host_resources` deletes what serves a custom host, of an LLMClient or a Proxy.
"""

import os
from string import Template
from typing import Optional

from smarter.apps.core.customdomain.models import CustomDomainDNS
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.kubernetes import (
    traefik_router_middlewares,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)

INGRESS_TEMPLATE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "../k8s/ingress.yaml.tpl"))
"""The path of the ingress's manifest template, in which :func:`apply_ingress_manifest` replaces the placeholders."""

API_SERVICE_NAME = "smarter-api"
"""
The Kubernetes Service of the platform's api, to which an LLMClient's ingress sends its requests.

The Helm chart names it ``<global.appName>-api``. See ``smarter.apiNames`` in
``helm/charts/smarter/templates/_helpers.tpl``.
"""

LEGACY_API_SERVICE_NAME = "smarter"
"""
The name of the api's Service before it was renamed to :data:`API_SERVICE_NAME`.

The Helm chart keeps a Service of this name, as an alias, until
:func:`smarter.apps.frontoffice.llmclient.tasks.retarget_ingresses.retarget_llmclient_ingresses` has updated the ingress
of every LLMClient.
"""


def apply_ingress_manifest(domain: str, cluster_issuer: Optional[str] = None) -> None:
    """
    Create the Kubernetes ingress of a host, or update it if it exists.

    cert-manager issues a TLS certificate for this host alone, not a wildcard certificate, and stores it in the secret
    ``<domain>-tls``. This takes minutes, and the function does not wait for it.

    :param domain: The host, e.g. an LLMClient's default host or custom host.
    :param cluster_issuer: The name of the cert-manager ClusterIssuer that issues the certificate. For a custom host, it
        is the custom domain's (:func:`smarter.apps.core.customdomain.cluster_issuer.cluster_issuer_name`). The default
        is the platform's, which can only answer challenges in the platform's own DNS zone.
    :raises KubernetesServiceError: If the cluster rejects the manifest.
    """
    if cluster_issuer is None:
        # the platform's ClusterIssuer is named after the DNS zone that it answers challenges in
        cluster_issuer = smarter_settings.environment_api_dns_domain
    ingress_values = {
        "app_name": smarter_settings.platform_name,
        "cluster_issuer": cluster_issuer,
        "environment_namespace": smarter_settings.environment_namespace,
        "domain": domain,
        "service_name": API_SERVICE_NAME,
        "router_middlewares": traefik_router_middlewares(smarter_settings.environment_namespace),
    }
    with open(INGRESS_TEMPLATE_PATH, encoding="utf-8") as ingress_template:
        manifest = Template(ingress_template.read()).substitute(ingress_values)
    infrastructure.kubernetes.apply_manifest(manifest)


def delete_custom_host_resources(hostname: str, zone_id: str, keep_ingress: bool = False) -> None:
    """
    Delete the A record of a custom host, and its ingress, certificate and secret.

    A record or resource that is already gone is not an error.

    :param hostname: The custom host, e.g. ``support.llmclients.example.com``.
    :param zone_id: The id of the custom domain's DNS zone, or an empty string if it has none.
    :param keep_ingress: Whether to delete only the A record, so that the host can be served again without a new
        certificate.
    """
    if smarter_settings.app_llmclient_tasks_create_dns_record and zone_id:
        if infrastructure.dns.delete_record(zone_id, hostname, "A"):
            logger.info("deleted the A record of %s", hostname)
        else:
            logger.info("no A record for %s, so there is nothing to delete.", hostname)
        CustomDomainDNS.delete_copy(zone_id, hostname, "A")
    if smarter_settings.app_llmclient_tasks_create_ingress_manifest and not keep_ingress:
        deleted = infrastructure.kubernetes.delete_ingress_resources(
            hostname=hostname, namespace=smarter_settings.environment_namespace
        )
        logger.info("deleted the ingress, certificate and secret of %s: %s", hostname, deleted)
