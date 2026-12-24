"""
The Celery task that keeps a context window that a model's rejection named.

It is queued by :func:`~smarter.apps.backoffice.provider.tasks.queue.queue_save_learned_context_window`, never with
``.delay()`` (ADR-030, rule 10). See :mod:`smarter.apps.backoffice.provider.context_windows`.
"""

from smarter.apps.backoffice.provider.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.provider.context_windows import save_context_window
from smarter.common.conf import smarter_settings
from smarter.workers.celery import app


@app.task(
    name=f"{TASK_NAME_PREFIX}.save_learned_context_window",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def save_learned_context_window(provider_id: int, model: str, context_window: int) -> None:
    """
    Keep the context window that a model's rejection named, on the model's ProviderModel row.

    Queued by :func:`~smarter.apps.backoffice.provider.tasks.queue.queue_save_learned_context_window`.

    :param provider_id: The Provider's id.
    :param model: The model's name.
    :param context_window: The window, in tokens.
    """
    save_context_window(provider_id, model, context_window)


__all__ = ["save_learned_context_window"]
