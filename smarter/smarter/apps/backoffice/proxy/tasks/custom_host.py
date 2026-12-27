"""
Celery tasks that serve a Proxy on its custom host, ``<name>.<domain>``, and stop serving it there.

A Proxy whose custom domain is verified answers at its custom host, e.g. ``openai.llm.example.com``. Serving it
there takes the same two steps as serving an LLMClient on its custom domain
(:mod:`smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api`):

1. **DNS**: an A record for the custom host, in the custom domain's DNS zone, a copy of the A record of the
   platform's API domain, so that it points to the platform.
2. **Ingress**: a Kubernetes ingress for the custom host. cert-manager issues the host's own TLS certificate
   for it, with the custom domain's ClusterIssuer (see :mod:`smarter.apps.core.customdomain.cluster_issuer`).

Both run on the infrastructure queue, and are idempotent. They are queued by
:mod:`smarter.apps.backoffice.proxy.tasks.queue`, never with ``.delay()`` (issue #1098).
"""

from typing import Optional

from smarter.apps.backoffice.proxy.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.customdomain.cluster_issuer import cluster_issuer_name
from smarter.apps.core.customdomain.models import CustomDomainDNS
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.frontoffice.llmclient.tasks.utils import apply_ingress_manifest
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.deploy_custom_host",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def deploy_custom_host(proxy_id: int) -> Optional[str]:
    """
    Serve a Proxy on its custom host: create the host's A record and ingress.

    :param proxy_id: The Proxy's id.
    :returns: The custom host, e.g. ``openai.llm.example.com``, or None if nothing was deployed, because the
        Proxy does not exist, or its custom domain is missing or not verified.
    """
    if not is_taskable():
        return None
    proxy = Proxy.objects.filter(id=proxy_id).select_related("custom_domain").first()
    if proxy is None:
        logger.warning("Proxy %s not found. Nothing to do.", proxy_id)
        return None
    custom_domain = proxy.custom_domain
    # custom_host is None unless the Proxy has a verified custom domain.
    custom_host = proxy.custom_host
    if custom_domain is None or not custom_host:
        logger.info("Proxy %s has no verified custom domain. Nothing to do.", proxy.name)
        return None

    if smarter_settings.app_llmclient_tasks_create_dns_record:
        # the custom host's A record is a copy of the platform API domain's, in the custom domain's own DNS zone.
        record, created = infrastructure.dns.create_domain_a_record(
            hostname=custom_host,
            api_host_domain=smarter_settings.environment_api_domain,
            zone_id=custom_domain.aws_hosted_zone_id,
        )
        # the owner reads the record in the custom domain's manifest and in the web console.
        CustomDomainDNS.save_copy(custom_domain, record)
        action = "created" if created else "verified"
        logger.info("%s the A record of %s", action, custom_host)
    if smarter_settings.app_llmclient_tasks_create_ingress_manifest:
        # the platform's ClusterIssuer can't answer challenges in the custom domain's DNS zone.
        cluster_issuer = cluster_issuer_name(custom_domain.domain_name)
        apply_ingress_manifest(custom_host, cluster_issuer=cluster_issuer)
        logger.info("applied the ingress of %s", custom_host)
    return custom_host


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_custom_host",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def delete_custom_host(hostname: str, zone_id: str) -> None:
    """
    Stop serving a Proxy on a custom host: delete the host's A record, and its ingress, certificate and secret.

    The Proxy may no longer exist, or may have another custom host now, so the task is given the host and the DNS
    zone, not the Proxy. A record or resource that is already gone is not an error.

    :param hostname: The custom host, e.g. ``openai.llm.example.com``.
    :param zone_id: The id of the custom domain's DNS zone, or an empty string if it has none.
    """
    if not is_taskable():
        return
    if smarter_settings.app_llmclient_tasks_create_dns_record and zone_id:
        if infrastructure.dns.delete_record(zone_id, hostname, "A"):
            logger.info("deleted the A record of %s", hostname)
        else:
            logger.info("no A record for %s, so there is nothing to delete.", hostname)
        CustomDomainDNS.delete_copy(zone_id, hostname, "A")
    if smarter_settings.app_llmclient_tasks_create_ingress_manifest:
        deleted = infrastructure.kubernetes.delete_ingress_resources(
            hostname=hostname, namespace=smarter_settings.environment_namespace
        )
        logger.info("deleted the ingress, certificate and secret of %s: %s", hostname, deleted)
