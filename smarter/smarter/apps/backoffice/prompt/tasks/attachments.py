"""
The Celery task that prepares a file that a person attached to a chat message.

The attachment api saves the upload in the platform's storage, and queues :func:`prepare_prompt_attachment`. The worker
shrinks an image, extracts a document's text, or transcribes a recording
(:mod:`smarter.apps.backoffice.llmtool.attachments`), and inserts the file's
:class:`~smarter.apps.backoffice.prompt.models.PromptMedia` row, for which the chat waits. A file that can't be read gets a
row too, which says why.

A file's name and contents are the person's, so nothing here logs them.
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
"""How long a file may take, in seconds, before the person is told that it took too long."""

TIME_LIMIT = 270
"""How long a file may take, in seconds, before Celery stops the worker's process."""


def transcribed(llmclient: Optional[LLMClient], content: bytes, extension: str) -> str:
    """
    Turn an attached recording into text, with the LLMClient's transcription model, which it is charged for.

    :param llmclient: The LLMClient of the chat.
    :param content: The recording.
    :param extension: Its format, e.g. ``mp3``.
    :returns: What is said in it.
    :raises AttachmentError: If the LLMClient has no transcription model, or it transcribed nothing.
    """
    # imported here: it imports the LLMClient's manifest and the provider's client, which only a recording needs.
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
    Save a prepared image in the storage, and return its row.

    :param prompt_id: The chat session's Prompt id.
    :param token: The image's token.
    :param name: Its name.
    :param image: The image.
    :returns: The row, which isn't saved.
    """
    # imported here: see transcribed().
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
    Save a document as the person attached it, with its text, or its pages' images.

    :param prompt_id: The chat session's Prompt id.
    :param token: The document's token.
    :param name: Its name.
    :param content: The file.
    :param prepared: Its text, or its pages.
    """
    # imported here: see transcribed().
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.media.files import object_key_of

    extension = extension_of(name)
    content_type = content_type_of(name)
    object_key = object_key_of(token, extension)
    infrastructure.storage.put_object(object_key, content, content_type)
    pages = []
    for number, page in enumerate(prepared.pages, start=1):
        pages.append(image_row(prompt_id, new_media_token(), f"{name[:200]}, page {number}", page))
    # the chat sends a document as soon as it finds its row, so the pages are saved in the same transaction.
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
    Record that a file can't be read, which the chat tells the person.

    :param prompt_id: The chat session's Prompt id.
    :param token: The file's token.
    :param name: Its name.
    :param size: Its size, in bytes.
    :param reason: Why, in words for the person.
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
    Prepare a file, and save its row.

    :param prompt: The chat session.
    :param token: The file's token.
    :param name: Its name.
    :param content: The file.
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
        # trying again would fail again: the person learns it now. The error's text may quote the file.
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
    Prepare a file that a person attached, insert its row, and delete the upload.

    A retry of a file that was prepared changes nothing. The upload of a chat session that is gone is only deleted.

    :param prompt_id: The chat session's Prompt id.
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
