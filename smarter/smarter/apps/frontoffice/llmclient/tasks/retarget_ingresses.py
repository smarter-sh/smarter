"""
The update of LLMClients' ingresses after the api's Kubernetes Service was renamed.

The Service was renamed from ``smarter``
(:data:`~smarter.apps.frontoffice.llmclient.tasks.utils.LEGACY_API_SERVICE_NAME`) to ``smarter-api``
(:data:`~smarter.apps.frontoffice.llmclient.tasks.utils.API_SERVICE_NAME`). An ingress that was created before still
refers to the old name, which the Helm chart keeps as an alias for one release. ``manage.py initialize_platform`` runs
``manage.py retarget_llmclient_ingresses``, so that each installation updates these ingresses before the alias is
removed.

**Safeguards**

- The ingresses are found by the default and custom hosts of the deployed LLMClients in the database. A search by label
  would also find the platform's own ingresses, which smarter-infrastructure manages.
- An ingress is updated only if it exists and refers to the old Service, so a second run changes nothing.
- The update applies the same template as a deployment
  (:func:`~smarter.apps.frontoffice.llmclient.tasks.utils.apply_ingress_manifest`), so the result is the same as that of
  a new deployment.
- Nothing is done on a platform that does not create ingresses (``app_llmclient_tasks_create_ingress_manifest``), or
  where Kubernetes is not configured, e.g. on a developer's computer.
"""

from typing import Optional

from smarter.apps.core.customdomain.cluster_issuer import cluster_issuer_name
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .utils import LEGACY_API_SERVICE_NAME, apply_ingress_manifest

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


def deployed_hosts() -> dict[str, Optional[str]]:
    """
    Return the hosts of all deployed LLMClients: the default host of each, and its custom host, if it has one.

    :returns: The ClusterIssuer of each host, keyed by host. It is None for a default host, whose certificate the
        platform's ClusterIssuer issues.
    """
    hosts: dict[str, Optional[str]] = {}
    for llmclient in LLMClient.objects.filter(deployed=True).select_related("user_profile__account", "custom_domain"):
        default_host = llmclient.default_host
        if default_host and default_host not in hosts:
            hosts[default_host] = None
        custom_host = llmclient.custom_host
        if custom_host and custom_host not in hosts and llmclient.custom_domain:
            hosts[custom_host] = cluster_issuer_name(llmclient.custom_domain.domain_name)
    return hosts


def backend_service_name(ingress: SmarterDictType) -> Optional[str]:
    """
    Return the name of the Service to which an ingress sends its requests.

    :param ingress: The ingress, as the Kubernetes api returns it.
    :returns: The Service of the first path of the first rule, or None if there is none.
    """
    spec = ingress.get("spec") or {}
    rules = spec.get("rules") or []
    if not rules:
        return None
    http = rules[0].get("http") or {}
    paths = http.get("paths") or []
    if not paths:
        return None
    backend = paths[0].get("backend") or {}
    service = backend.get("service") or {}
    return service.get("name")


def retarget_llmclient_ingresses(dry_run: bool = False) -> list[str]:
    """
    Update the ingress of each deployed LLMClient's hosts that still refers to the old Service.

    :param dry_run: Whether only to find and log the ingresses, without changing them.
    :returns: The hosts whose ingresses were updated, or would be updated if it is a dry run.
    """
    if not smarter_settings.app_llmclient_tasks_create_ingress_manifest:
        logger.info("skipped: this platform doesn't create LLMClient ingresses.")
        return []
    if not infrastructure.kubernetes.ready:
        logger.info("skipped: Kubernetes isn't configured.")
        return []

    namespace = smarter_settings.environment_namespace
    retargeted: list[str] = []
    for host, cluster_issuer in deployed_hosts().items():
        ingress = infrastructure.kubernetes.get_resource("ingress", host, namespace)
        if ingress is None:
            continue
        if backend_service_name(ingress) != LEGACY_API_SERVICE_NAME:
            continue
        if not dry_run:
            apply_ingress_manifest(host, cluster_issuer=cluster_issuer)
        retargeted.append(host)
        logger.info("%s the ingress of %s", "would retarget" if dry_run else "retargeted", host)
    logger.info("%d ingresses %s.", len(retargeted), "would be retargeted" if dry_run else "retargeted")
    return retargeted
