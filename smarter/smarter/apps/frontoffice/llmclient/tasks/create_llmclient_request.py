"""
The task that records the requests to LLMClients.

A worker writes the record, so that the user of a chat does not wait for the database. The receiver of
``llmclient_called`` queues the task, with
:func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_llmclient_request`.
"""

from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientRequests
from smarter.apps.frontoffice.llmclient.signals import (
    post_create_llmclient_request,
    pre_create_llmclient_request,
)
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_llmclient_request.create_llmclient_request",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_llmclient_request(llmclient_id: int, request_data: SmarterDictType):
    """
    Save a request to an LLMClient, and its session key, as an ``LLMClientRequests`` record.

    An exception makes Celery retry the task, including ``LLMClient.DoesNotExist`` for an LLMClient that was deleted
    after the request.

    :param llmclient_id: The LLMClient's id.
    :param request_data: The request's body.
    :raises LLMClient.DoesNotExist: If the LLMClient does not exist.
    """

    task_id = create_llmclient_request.request.id
    pre_create_llmclient_request.send(
        sender=create_llmclient_request, llmclient_id=llmclient_id, request_data=request_data, task_id=task_id
    )
    session_key = request_data.get(SMARTER_CHAT_SESSION_KEY_NAME)
    llmclient = LLMClient.objects.get(id=llmclient_id)
    LLMClientRequests.objects.create(llmclient=llmclient, request=request_data, session_key=session_key)
    post_create_llmclient_request.send(
        sender=create_llmclient_request, llmclient_id=llmclient_id, request_data=request_data, task_id=task_id
    )
