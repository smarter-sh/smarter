"""
Celery tasks for undeploying llmclient default API domains.

This module defines Celery tasks for reversing llmclient deployments by destroying the customer API default domain A record and updating deployment status.

Main Tasks
----------

- undeploy_default_api(llmclient_id):
    Reverses an llmclient deployment by destroying the customer API default domain A record and updating the llmclient's deployment state.

Signals
-------

- pre_undeploy_default_api: Sent before undeployment of the default API begins.
- post_undeploy_default_api: Sent after undeployment of the default API is completed.

Configuration
-------------

Celery task behavior (retries, backoff, queue) is controlled by `smarter_settings`.

Logging
-------

Task execution and undeployment actions are logged using the smarter logging library, with waffle switches for task and llmclient logging.

Usage
-----

Queue it with :func:`smarter.apps.frontoffice.llmclient.tasks.queue.queue_undeploy_default_api`, never with ``.delay()`` (issue #1098):

    queue_undeploy_default_api(llmclient)

Raises
------

LLMClient.DoesNotExist
    If the LLMClient with the given ID does not exist.
Exception
    Any exception during task execution will trigger a retry according to Celery settings.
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
    Reverse a LLMClient deployment by destroying the customer API default domain A record for an llmclient.

    This Celery task performs the following steps:

    1. Sends a pre-undeploy signal for the llmclient API.
    2. Logs the undeployment request.
    3. Retrieves the LLMClient instance by ID, and locks its row until its state is saved, so that a
       deploy_default_api task of the same llmclient waits.
    4. Does nothing if the llmclient is deployed. The task is queued when an llmclient is saved as not
       deployed, e.g. by ``LLMClient.save()`` or the undeploy_llmclient command, so an llmclient that
       is deployed was deployed again since, and a deploy_default_api task is queued.
    5. Destroys the Route53 A record of the llmclient's default api domain.
    6. Resets the DNS verification status, saves the llmclient and sends a post-undeploy signal.

    Parameters
    ----------
    llmclient_id : int
        The primary key of the LLMClient instance to be undeployed.

    Signals
    -------
    pre_undeploy_default_api : django.dispatch.Signal
        Sent before undeployment of the default API begins.
    post_undeploy_default_api : django.dispatch.Signal
        Sent after undeployment of the default API is completed.

    Raises
    ------
    LLMClient.DoesNotExist
        If the LLMClient with the given ID does not exist.
    Exception
        Any exception raised during the undeployment process will trigger a retry according to Celery settings.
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
