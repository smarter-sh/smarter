"""
The task that removes an LLMClient from its default host.

It deletes the host's A record, so that the host no longer resolves. The Kubernetes ingress and the certificate remain,
and are used again if the LLMClient is deployed again. Queue the task with
:func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_undeploy_default_api`, not with ``.delay()``.
"""

from django.db import transaction

from smarter.apps.core.infrastructure.services import is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.signals import (
    post_undeploy_default_api,
    pre_undeploy_default_api,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .destroy_domain_a_record import destroy_domain_A_record

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.undeploy_default_api.undeploy_default_api",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def undeploy_default_api(llmclient_id: int):
    """
    Delete the A record of an LLMClient's default host, and reset its DNS verification status.

    The task is queued when an LLMClient is saved as not deployed. If the LLMClient is deployed when the task runs, it
    was deployed again in the meantime, and the task does nothing. It locks the LLMClient's row until the new status is
    saved, so that a ``deploy_default_api`` task that runs at the same time waits.

    It does nothing if the cloud provider or its DNS service is not ready
    (:func:`~smarter.apps.core.infrastructure.services.is_taskable`). An LLMClient that does not exist is reported with
    ``post_undeploy_default_api``, and is not retried. An exception makes Celery retry the task.

    :param llmclient_id: The LLMClient's id.
    """
    if not is_taskable():
        return

    task_id = undeploy_default_api.request.id
    pre_undeploy_default_api.send(sender=undeploy_default_api, llmclient_id=llmclient_id, task_id=task_id)

    llmclient: LLMClient
    # lock the llmclient's row, so that a deploy_default_api task that runs at the same time waits
    # until the A record is destroyed and the llmclient's state is saved. See deploy_default_api.
    with transaction.atomic():
        try:
            llmclient = LLMClient.objects.select_for_update().get(id=llmclient_id)
        except LLMClient.DoesNotExist:
            post_undeploy_default_api.send(
                sender=undeploy_default_api,
                llmclient_id=llmclient_id,
                success=False,
                outcome="it was not found",
                task_id=task_id,
            )
            return None

        # this task is queued when an llmclient is saved as not deployed. If it is deployed now, then it
        # was deployed again since, and a deploy_default_api task is queued, so undeploying it would
        # destroy the A record of an llmclient that is meant to be deployed.
        if llmclient.deployed:
            post_undeploy_default_api.send(
                sender=undeploy_default_api,
                llmclient_id=llmclient_id,
                outcome=f"{llmclient.name} was deployed again since this task was queued. Nothing to do",
                task_id=task_id,
            )
            return None

        # the A record is the default host's, which in local Docker differs from the default url's host.
        hostname = llmclient.default_host
        destroy_domain_A_record(
            hostname=hostname, api_host_domain=smarter_settings.environment_api_domain, task_id=task_id
        )

        llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.NOT_VERIFIED
        llmclient.save(asynchronous=True)
    post_undeploy_default_api.send(sender=undeploy_default_api, llmclient_id=llmclient_id, task_id=task_id)
