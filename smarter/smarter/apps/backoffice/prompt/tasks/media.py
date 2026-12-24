"""
The Celery tasks that record the file of an image or a recording that the LLM made, and delete it with its row.

A media tool (:mod:`smarter.apps.backoffice.llmtool.media`) saves the file in the platform's storage, gives the LLM its
link, and queues :func:`save_prompt_media` for its row, so the prompt doesn't wait for the database. A :class:`~smarter.apps.backoffice.prompt.models.PromptMedia` row is deleted with its chat session, e.g. when the
history is purged, or a visitor asks to be forgotten. Its receiver
(:mod:`smarter.apps.backoffice.prompt.receivers`) queues :func:`delete_prompt_media_object` with
:func:`~smarter.apps.backoffice.prompt.tasks.queue.queue_delete_prompt_media_object`, so the object in the platform's
storage goes too, and the request that deleted the session doesn't wait for the storage.
"""

from smarter.apps.backoffice.prompt.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.prompt.models import PromptMedia
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.save_prompt_media",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def save_prompt_media(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    prompt_id: int,
    kind: str,
    token: str,
    object_key: str,
    content_type: str,
    extension: str,
    size: int,
) -> None:
    """
    Insert the row of an image or a recording that the LLM made, whose file is already in the storage.

    A retry of a row that was saved changes nothing: the token is unique.

    :param prompt_id: The id of the Prompt that made it.
    :param kind: :attr:`PromptMedia.Kinds.IMAGE` or :attr:`PromptMedia.Kinds.SPEECH`.
    :param token: The secret part of its url.
    :param object_key: Its key in the storage.
    :param content_type: Its MIME type.
    :param extension: Its extension.
    :param size: Its size, in bytes.
    """
    defaults = {
        "prompt_id": prompt_id,
        "kind": kind,
        "object_key": object_key,
        "content_type": content_type,
        "extension": extension,
        "size": size,
    }
    media, created = PromptMedia.objects.get_or_create(token=token, defaults=defaults)
    if created:
        logger.info("saved media %s of prompt %s", media.pk, prompt_id)


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_prompt_media_object",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def delete_prompt_media_object(object_key: str) -> None:
    """
    Delete the file of an image or a recording from the platform's storage.

    Deleting a file that is already gone is not an error. A failure is retried.

    :param object_key: The file's key in the storage, e.g. ``chat-media/kV3....png``.
    """
    infrastructure.storage.delete_object(object_key)
    logger.info("deleted the media file %s", object_key)


__all__ = ["delete_prompt_media_object", "save_prompt_media"]
