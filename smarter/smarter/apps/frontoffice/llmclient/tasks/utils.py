"""
Celery tasks for llmclient app.

These tasks are long-running and/or i/o intensive operations that are managed by Celery.
They are intended to be called asynchronously from the main application.
"""

import os
from string import Template
from typing import Optional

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

API_SERVICE_NAME = "smarter-api"
"""
The Kubernetes Service of the platform's api, which an LLMClient's ingress sends its requests to.

The Helm chart names it ``<global.appName>-api`` (see ``smarter.apiNames`` in ``helm/charts/smarter/templates/_helpers.tpl``).
"""

LEGACY_API_SERVICE_NAME = "smarter"
"""
The api's Service's name before it was renamed to :data:`API_SERVICE_NAME`.

The Helm chart keeps a Service of this name, an alias, until every LLMClient's ingress has been
retargeted by :func:`smarter.apps.frontoffice.llmclient.tasks.retarget_ingresses.retarget_llmclient_ingresses`.
"""


def apply_ingress_manifest(domain: str, cluster_issuer: Optional[str] = None) -> None:
    """
    Create, or update, the Kubernetes ingress of an llmclient's hostname.

    cert-manager issues the hostname's own TLS certificate for the ingress, into the secret
    ``<domain>-tls``: one certificate per host, never a wildcard.

    :param domain: The hostname, e.g. an llmclient's default host or custom host.
    :param cluster_issuer: The cert-manager ClusterIssuer that issues it: for a custom host, its custom
        domain's (see :func:`smarter.apps.core.customdomain.cluster_issuer.cluster_issuer_name`), or None for
        the platform's, which can only answer challenges in the platform's own DNS zone.
    :raises SmarterException: If the manifest cannot be applied.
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
