"""
Celery tasks that verify a Provider and its models, with their test banks.

Each is queued by a function of :mod:`smarter.apps.backoffice.provider.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10).
"""

from smarter.apps.backoffice.provider.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.provider.verification import (
    verify_provider as verification_verify_provider,
)
from smarter.apps.backoffice.provider.verification import (
    verify_provider_model as verification_verify_provider_model,
)
from smarter.common.conf import smarter_settings
from smarter.workers.celery import app


@app.task(
    name=f"{TASK_NAME_PREFIX}.verify_provider_model",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def verify_provider_model(provider_model_id):
    """
    Run the test bank on a provider model.

    Queued by :func:`~smarter.apps.backoffice.provider.tasks.queue.queue_verify_provider_model`.

    :param provider_model_id: The ProviderModel's id.
    """
    verification_verify_provider_model(provider_model_id=provider_model_id)


@app.task(
    name=f"{TASK_NAME_PREFIX}.verify_provider",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def verify_provider(provider_id):
    """
    Run the test bank on a provider.

    Queued by :func:`~smarter.apps.backoffice.provider.tasks.queue.queue_verify_provider`.

    :param provider_id: The Provider's id.
    """
    verification_verify_provider(provider_id=provider_id)


__all__ = ["verify_provider", "verify_provider_model"]
