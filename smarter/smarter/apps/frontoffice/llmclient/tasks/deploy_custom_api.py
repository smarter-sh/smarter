"""
The task that deploys an LLMClient on its custom host, e.g. ``support.llmclients.example.com``.

An LLMClient whose custom domain is verified is also served at ``<llmclient>.<custom domain>``. As for its default host,
this requires two resources:

1. **An A record**, in the custom domain's own DNS zone. It is a copy of the A record of the platform's api domain, so
   the host resolves to the platform.
2. **A Kubernetes ingress**. cert-manager issues the host's TLS certificate with the ClusterIssuer of the custom domain,
   which can answer challenges in the custom domain's zone (:mod:`smarter.apps.core.customdomain.cluster_issuer`).

The custom domain itself is verified by :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain`. Queue the
task with :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_deploy_custom_api`, not with ``.delay()``.
"""

from typing import Optional

from smarter.apps.core.customdomain.cluster_issuer import cluster_issuer_name
from smarter.apps.core.customdomain.models import CustomDomainDNS
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.signals import (
    post_deploy_custom_api,
    pre_deploy_custom_api,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .utils import apply_ingress_manifest

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.deploy_custom_api.deploy_custom_api",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def deploy_custom_api(llmclient_id: int) -> Optional[str]:
    """
    Create the A record and the ingress of an LLMClient's custom host, or update those that exist.

    The task is idempotent. It does not wait for the certificate. An exception makes Celery retry it.

    :param llmclient_id: The LLMClient's id.
    :returns: The custom host, or None if nothing was deployed, because the LLMClient does not exist or is not deployed,
        its custom domain is missing or not verified, or the DNS service is not ready.
    """
    task_id = deploy_custom_api.request.id
    if not is_taskable():
        return None
    llmclient = LLMClient.objects.filter(id=llmclient_id).select_related("custom_domain").first()
    if llmclient is None:
        logger.warning("LLMClient %s not found. Nothing to do. task_id: %s", llmclient_id, task_id)
        return None
    custom_domain = llmclient.custom_domain
    # custom_host is None unless the llmclient has a verified custom domain.
    custom_host = llmclient.custom_host
    if not llmclient.deployed or not custom_domain or not custom_host:
        logger.info(
            "LLMClient %s is not deployed, or has no verified custom domain. Nothing to do. task_id: %s",
            llmclient.name,
            task_id,
        )
        return None

    pre_deploy_custom_api.send(
        sender=deploy_custom_api,
        llmclient_id=llmclient_id,
        name=llmclient.name,
        custom_host=custom_host,
        task_id=task_id,
    )

    if smarter_settings.app_llmclient_tasks_create_dns_record:
        # the custom host's A record is a copy of the platform API domain's A record, in the
        # custom domain's own DNS zone.
        record, created = infrastructure.dns.create_domain_a_record(
            hostname=custom_host,
            api_host_domain=llmclient.base_api_domain,
            zone_id=custom_domain.aws_hosted_zone_id,
        )
        # the owner reads the record in the custom domain's manifest and in the web console.
        CustomDomainDNS.save_copy(custom_domain, record)
        logger.info("%s the A record of %s task_id: %s", "created" if created else "verified", custom_host, task_id)
    if smarter_settings.app_llmclient_tasks_create_ingress_manifest:
        # cert-manager issues the custom host's own TLS certificate for its ingress, with the custom domain's
        # ClusterIssuer: the platform's can't answer challenges in the custom domain's DNS zone.
        cluster_issuer = cluster_issuer_name(custom_domain.domain_name)
        apply_ingress_manifest(custom_host, cluster_issuer=cluster_issuer)
        logger.info("applied the ingress of %s task_id: %s", custom_host, task_id)

    post_deploy_custom_api.send(sender=deploy_custom_api, llmclient_id=llmclient_id, task_id=task_id)
    return custom_host
