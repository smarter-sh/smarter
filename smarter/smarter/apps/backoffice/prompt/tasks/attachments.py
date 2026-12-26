"""
The Celery task that prepares a file attached to a chat message.

The attachment API saves an upload to the platform's storage, and queues :func:`prepare_prompt_attachment`. The worker
resizes an image, extracts the text of a document, or transcribes a recording
(:mod:`smarter.apps.backoffice.llmtool.attachments`). It then inserts the file's
:class:`~smarter.apps.backoffice.prompt.models.PromptMedia` row, for which the chat polls. A file that cannot be read
also receives a row, which records the reason.

File names and contents are the user's private data, and are therefore never logged.
"""

from typing import Optional

from celery.exceptions import SoftTimeLimitExceeded
from django.db import transaction

from smarter.apps.backoffice.llmtool.attachments.exceptions import AttachmentError
from smarter.apps.backoffice.llmtool.attachments.images import PreparedImage
from smarter.apps.backoffice.llmtool.attachments.prepare import (
    PreparedFile,
    prepare_file,
)
from smarter.apps.backoffice.llmtool.attachments.service import (
    content_type_of,
    extension_of,
    upload_key,
)
from smarter.apps.backoffice.prompt.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.prompt.models import Prompt, PromptMedia
from smarter.apps.backoffice.prompt.models.prompt_media import new_media_token
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)

SOFT_TIME_LIMIT = 240
"""The time, in seconds, after which preparation is abandoned and the file is recorded as failed."""

TIME_LIMIT = 270
"""The time, in seconds, after which Celery terminates the worker process.

It exceeds :data:`SOFT_TIME_LIMIT`, which leaves time to record the failure.
"""


def transcribed(llmclient: Optional[LLMClient], content: bytes, extension: str) -> str:
    """
    Transcribe an attached recording with the LLMClient's transcription model.

    The transcription is charged to the LLMClient.

    :param llmclient: The chat's LLMClient.
    :param content: The recording.
    :param extension: The recording's format, e.g. ``mp3``.
    :returns: The transcript.
    :raises AttachmentError: If the LLMClient has no transcription model, its budget is exhausted, or transcription
        fails.
    """
    # imported lazily: it imports the LLMClient's manifest and the provider's client, which only recordings require.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.media.transcription import (
        TranscriptionError,
        transcribe_recording,
    )

    settings = llmclient.media_settings() if llmclient is not None else None
    if llmclient is None or settings is None or settings.transcription is None:
        raise AttachmentError("This assistant can't listen to recordings.")
    try:
        transcript = transcribe_recording(llmclient, content, extension)
    except TranscriptionError as e:
        raise AttachmentError(str(e)) from e
    except SmarterBudgetExceededError as e:
        raise AttachmentError("The recording can't be transcribed: the assistant's budget is used up.") from e
    return transcript.text


def image_row(prompt_id: int, token: str, name: str, image: PreparedImage) -> PromptMedia:
    """
    Save a prepared image to storage, and create its row without saving it to the database.

    :param prompt_id: The id of the chat session's Prompt.
    :param token: The image's token.
    :param name: The image's name.
    :param image: The prepared image.
    :returns: The unsaved row.
    """
    # imported lazily: see transcribed().
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.media.files import object_key_of

    object_key = object_key_of(token, image.extension)
    infrastructure.storage.put_object(object_key, image.content, image.content_type)
    row = PromptMedia(
        prompt_id=prompt_id,
        kind=PromptMedia.Kinds.IMAGE,
        token=token,
        object_key=object_key,
        content_type=image.content_type,
        extension=image.extension,
        size=len(image.content),
        is_attachment=True,
        name=name,
        width=image.width,
        height=image.height,
    )
    return row


def save_document(prompt_id: int, token: str, name: str, content: bytes, prepared: PreparedFile) -> None:
    """
    Save an attached document in its original form, together with its extracted text or page images.

    :param prompt_id: The id of the chat session's Prompt.
    :param token: The document's token.
    :param name: The document's name.
    :param content: The original file's contents.
    :param prepared: The document's text, or the page images of a scanned PDF.
    """
    # imported lazily: see transcribed().
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.media.files import object_key_of

    extension = extension_of(name)
    content_type = content_type_of(name)
    object_key = object_key_of(token, extension)
    infrastructure.storage.put_object(object_key, content, content_type)
    pages = []
    for number, page in enumerate(prepared.pages, start=1):
        pages.append(image_row(prompt_id, new_media_token(), f"{name[:200]}, page {number}", page))
    # the document can be sent as soon as its row is visible, so its pages must be committed in the same transaction.
    with transaction.atomic():
        document = PromptMedia.objects.create(
            prompt_id=prompt_id,
            kind=PromptMedia.Kinds.DOCUMENT,
            token=token,
            object_key=object_key,
            content_type=content_type,
            extension=extension,
            size=len(content),
            is_attachment=True,
            name=name,
            text=prepared.text,
        )
        for row in pages:
            row.document = document
            row.save()


def save_failure(prompt_id: int, token: str, name: str, size: int, reason: str) -> None:
    """
    Record that a file could not be prepared, with the reason that the chat displays to the user.

    :param prompt_id: The id of the chat session's Prompt.
    :param token: The file's token.
    :param name: The file's name.
    :param size: The file's size, in bytes.
    :param reason: The reason, in language suitable for the user. It is truncated to 255 characters.
    """
    PromptMedia.objects.create(
        prompt_id=prompt_id,
        kind=PromptMedia.Kinds.DOCUMENT,
        token=token,
        content_type=content_type_of(name),
        extension=extension_of(name),
        size=size,
        is_attachment=True,
        name=name,
        status=PromptMedia.Statuses.FAILED,
        error=reason[:255],
    )


def prepare_and_save(prompt: Prompt, token: str, name: str, content: bytes) -> None:
    """
    Prepare a file, and save either the result or the reason for the failure.

    :param prompt: The chat session's Prompt.
    :param token: The file's token.
    :param name: The file's name.
    :param content: The file's contents.
    """
    try:
        prepared = prepare_file(
            content, name, lambda recording, extension: transcribed(prompt.llmclient, recording, extension)
        )
    except AttachmentError as e:
        logger.info("prompt %s: an attached file can't be read", prompt.pk)
        save_failure(prompt.pk, token, name, len(content), str(e))
        return
    except SoftTimeLimitExceeded:
        logger.warning("prompt %s: an attached file took longer than %s seconds", prompt.pk, SOFT_TIME_LIMIT)
        save_failure(prompt.pk, token, name, len(content), "The file took too long to read. Attach a smaller one.")
        return
    except Exception as e:  # pylint: disable=broad-exception-caught
        # a retry would fail in the same way, so record the failure now. Log only the exception's class, because its
        # message may quote the file.
        logger.error("prompt %s: preparing an attached file raised %s", prompt.pk, type(e).__name__)
        save_failure(prompt.pk, token, name, len(content), "The file can't be read.")
        return
    if prepared.image is not None:
        row = image_row(prompt.pk, token, name, prepared.image)
        row.save()
    else:
        save_document(prompt.pk, token, name, content, prepared)
    logger.info("prompt %s: an attached file is ready", prompt.pk)


@app.task(
    name=f"{TASK_NAME_PREFIX}.prepare_prompt_attachment",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
    soft_time_limit=SOFT_TIME_LIMIT,
    time_limit=TIME_LIMIT,
)
def prepare_prompt_attachment(prompt_id: int, token: str, name: str) -> None:
    """
    Prepare an attached file, insert its row, and delete the upload.

    The task is idempotent: if the file already has a row, only the upload is deleted. The same applies if the chat
    session no longer exists.

    :param prompt_id: The id of the chat session's Prompt.
    :param token: The file's token.
    :param name: The file's name.
    """
    key = upload_key(token)
    if not PromptMedia.objects.filter(token=token).exists():
        prompt = Prompt.objects.select_related("llmclient").filter(pk=prompt_id).first()
        if prompt is not None:
            content = infrastructure.storage.get_object(key)
            prepare_and_save(prompt, token, name, content)
    infrastructure.storage.delete_object(key)


__all__ = ["prepare_prompt_attachment"]
