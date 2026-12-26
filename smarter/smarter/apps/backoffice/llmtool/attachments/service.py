"""
Accept uploaded attachments, report their status, and build the messages that include them.

The chat's attachment API (:class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptAttachmentView`) uploads a
file with :func:`upload_attachment`, and polls :func:`attachment_statuses` until the worker has prepared it. The prompt
that sends the message references its files by token. The harness loads them with :func:`attachments_to_send`, and
:func:`message_parts` adds them to the message.

A file's token is the secret component of its link. A token is accepted only within the chat session to which the file
was uploaded.
"""

import math
import mimetypes
import os
import re
from collections.abc import Sequence
from typing import Optional

from django.core.files.uploadedfile import UploadedFile
from openai.types.chat import ChatCompletionContentPartParam

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiAttachment
from smarter.apps.backoffice.prompt.models.prompt_media import (
    PromptMedia,
    new_media_token,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    attachments_of,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.messages import text_part

from .const import (
    DOCUMENT_PART_CHARACTERS,
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENTS_PER_MESSAGE,
    MAX_NAME_LENGTH,
    OPEN_ATTACHMENT,
    UPLOAD_KEY_PREFIX,
)
from .exceptions import AttachmentError
from .view import image_part

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

FILE_KINDS = {
    "sql": "a SQL file",
    "py": "a Python file",
    "ipynb": "a Jupyter notebook",
    "js": "a JavaScript file",
    "jsx": "a JavaScript file",
    "ts": "a TypeScript file",
    "tsx": "a TypeScript file",
    "json": "a JSON file",
    "yaml": "a YAML file",
    "yml": "a YAML file",
    "xml": "an XML file",
    "html": "an HTML file",
    "htm": "an HTML file",
    "css": "a CSS file",
    "csv": "a CSV file",
    "md": "a Markdown file",
    "txt": "a text file",
    "log": "a log file",
    "pdf": "a PDF",
    "docx": "a Word document",
    "xlsx": "an Excel workbook",
    "xls": "an Excel workbook",
    "pptx": "a PowerPoint presentation",
    "eml": "an email",
    "mp3": "a recording",
    "m4a": "a recording",
    "wav": "a recording",
    "ogg": "a recording",
    "flac": "a recording",
    "webm": "a recording",
    "mp4": "a video",
}
"""The description of each type of file that the LLM receives, keyed by file extension."""

UNNAMED = "file"
"""The name given to a file that was uploaded without one, such as a pasted image."""


def clean_name(name: str) -> str:
    """
    Sanitize the name of an uploaded file.

    Directory components, control characters, and characters that could corrupt an HTTP header or the text sent to the
    LLM are removed, and the result is truncated to :data:`~.const.MAX_NAME_LENGTH` characters.

    :param name: The name, as sent by the user's browser.
    :returns: The sanitized name, or :data:`UNNAMED` if nothing remains.
    """
    # Windows paths use backslashes as separators.
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    # \x00-\x1f and \x7f are control characters, such as line breaks.
    cleaned = re.sub(r'[\x00-\x1f\x7f"<>]', "", base).strip()
    stem, extension = os.path.splitext(cleaned)
    shortened = stem[: MAX_NAME_LENGTH - len(extension)] + extension
    return shortened[:MAX_NAME_LENGTH] or UNNAMED


def extension_of(name: str) -> str:
    """
    Return the extension to use in a file's link.

    :param name: The file's name.
    :returns: The name's extension, reduced to at most eight lowercase letters and digits, or ``bin`` if it has none.
    """
    extension = os.path.splitext(name)[1].lower()
    letters = re.sub(r"[^a-z0-9]", "", extension)
    return letters[:8] or "bin"


def content_type_of(name: str) -> str:
    """
    Return the MIME type of a document, inferred from its name.

    :param name: The file's name.
    :returns: The MIME type, or ``application/octet-stream`` if it is unknown.
    """
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def upload_key(token: str) -> str:
    """
    Return the storage key under which an upload is held until the worker has prepared it.

    :param token: The file's token.
    :returns: The key, e.g. ``chat-uploads/kV3...``.
    """
    return f"{UPLOAD_KEY_PREFIX}/{token}"


def attachment_of(row: PromptMedia) -> PromptChatApiAttachment:
    """
    Return the chat API's representation of an attached file.

    :param row: The file's row.
    :returns: The file's token, name, type, status, error, link, size and dimensions.
    """
    # imported here to avoid a circular import: the module imports the LLMClient's manifest, which imports the harness,
    # which imports this module.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.media.files import media_url

    url = None
    if row.object_key:
        url = media_url(row.token, row.extension)
    attachment = PromptChatApiAttachment(
        token=row.token,
        name=row.name,
        kind=row.kind,  # type: ignore[arg-type]
        status=row.status,  # type: ignore[arg-type]
        error=row.error or None,
        url=url,
        size=row.size,
        width=row.width,
        height=row.height,
    )
    return attachment


def attachment_rows(prompt_id: int, tokens: Sequence[str]) -> dict[str, PromptMedia]:
    """
    Return the rows of a chat session's attachments that the worker has finished processing.

    A file has no row until it has been prepared or has failed. The rows' ``text`` is deferred, because it can be large.

    :param prompt_id: The id of the chat session's Prompt.
    :param tokens: The files' tokens.
    :returns: The rows that exist, keyed by token.
    """
    rows = PromptMedia.objects.filter(prompt_id=prompt_id, is_attachment=True, document=None, token__in=tokens)
    found = {row.token: row for row in rows.defer("text")}
    return found


def upload_attachment(prompt_id: int, upload: Optional[UploadedFile], maximum: int) -> PromptChatApiAttachment:
    """
    Save an uploaded file to storage, and queue the task that prepares it.

    :param prompt_id: The id of the chat session's Prompt.
    :param upload: The uploaded file, or None if the request contained none.
    :param maximum: The maximum number of files that the LLMClient accepts per conversation.
    :returns: The file, with the status ``processing``.
    :raises AttachmentError: If the file is missing, empty or too large, or the conversation has reached its maximum.
    :raises StorageServiceError: If the file cannot be saved to storage.
    """
    # imported here to avoid a circular import: the queue imports the tasks, which import this module.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.prompt.tasks.queue import (
        queue_prepare_prompt_attachment,
    )

    if upload is None or not upload.size:
        raise AttachmentError("The file is empty.")
    if upload.size > MAX_ATTACHMENT_BYTES:
        megabytes = MAX_ATTACHMENT_BYTES // (1024 * 1024)
        raise AttachmentError(f"The file is larger than {megabytes} MB.")
    attached = PromptMedia.objects.filter(prompt_id=prompt_id, is_attachment=True, document=None).count()
    if attached >= maximum:
        raise AttachmentError(f"This conversation already has {maximum} files, the most that it can have.")
    token = new_media_token()
    name = clean_name(upload.name or "")
    infrastructure.storage.put_object(upload_key(token), upload.read())
    queue_prepare_prompt_attachment(prompt_id, token, name)
    logger.info("prompt %s: a file of %s bytes was attached", prompt_id, upload.size)
    return PromptChatApiAttachment(token=token, name=name, status="processing", size=upload.size)


def attachment_statuses(prompt_id: int, tokens: Sequence[str]) -> list[PromptChatApiAttachment]:
    """
    Return the current status of attached files.

    :param prompt_id: The id of the chat session's Prompt.
    :param tokens: The files' tokens.
    :returns: The files, in the order of their tokens. A file that has no row is reported as ``processing``.
    """
    rows = attachment_rows(prompt_id, tokens)
    statuses = []
    for token in tokens:
        row = rows.get(token)
        if row is None:
            statuses.append(PromptChatApiAttachment(token=token, status="processing"))
            continue
        statuses.append(attachment_of(row))
    return statuses


def remove_attachment(prompt_id: int, token: str, thread: Sequence[SmarterThreadMessage]) -> None:
    """
    Delete a file that the user removed from a message before sending it.

    :param prompt_id: The id of the chat session's Prompt.
    :param token: The file's token.
    :param thread: The conversation's messages, whose attachments cannot be deleted.
    :raises AttachmentError: If the file has already been sent.
    """
    for message in thread:
        for attachment in attachments_of(message):
            if attachment.get("token") == token:
                raise AttachmentError("The file was already sent.")
    PromptMedia.objects.filter(prompt_id=prompt_id, is_attachment=True, document=None, token=token).delete()


def attachments_to_send(prompt_id: int, tokens: Sequence[str]) -> list[PromptMedia]:
    """
    Return the files to include in a message that is being sent.

    :param prompt_id: The id of the chat session's Prompt.
    :param tokens: The files' tokens. Duplicates are ignored.
    :returns: The files' rows, in the order of their tokens.
    :raises AttachmentError: If there are more than :data:`~.const.MAX_ATTACHMENTS_PER_MESSAGE` files, or one is not
        ready.
    """
    # dict.fromkeys() removes duplicates and preserves the order.
    distinct = list(dict.fromkeys(tokens))
    if len(distinct) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise AttachmentError(f"A message can have at most {MAX_ATTACHMENTS_PER_MESSAGE} files.")
    rows = attachment_rows(prompt_id, distinct)
    files = []
    for token in distinct:
        row = rows.get(token)
        if row is None or row.status != PromptMedia.Statuses.READY:
            raise AttachmentError("An attached file isn't ready. Wait until it is, or remove it.")
        files.append(row)
    return files


def image_urls_of(row: PromptMedia) -> list[str]:
    """
    Return the links to the images that represent an attached file to the LLM.

    :param row: The file's row.
    :returns: The link to an image, the links to the page images of a scanned PDF, or an empty list for a document with
        text.
    """
    # imported here: see attachment_of().
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.media.files import media_url

    if row.kind == PromptMedia.Kinds.IMAGE:
        return [media_url(row.token, row.extension)]
    urls = []
    for page in PromptMedia.objects.filter(document=row).order_by("id"):
        urls.append(media_url(page.token, page.extension))
    return urls


def document_parts(text: str) -> int:
    """
    Return the number of parts into which a document's text is divided.

    :param text: The document's text.
    :returns: The number of parts, each of at most :data:`~.const.DOCUMENT_PART_CHARACTERS` characters.
    """
    # math.ceil() rounds up, to count a final part that is shorter than the others.
    return math.ceil(len(text) / DOCUMENT_PART_CHARACTERS)


def document_part(text: str, part: int) -> str:
    """
    Return one part of a document's text.

    :param text: The document's text.
    :param part: The number of the part, starting at 1.
    :returns: The text of the part.
    """
    start = (part - 1) * DOCUMENT_PART_CHARACTERS
    return text[start : start + DOCUMENT_PART_CHARACTERS]


def attachment_parts(row: PromptMedia, number: int) -> list[ChatCompletionContentPartParam]:
    """
    Return the content parts that represent an attached file in the user's message.

    :param row: The file's row.
    :param number: The file's number within the conversation, by which the LLM can reopen it.
    :returns: A text part that describes the file and contains the first part of a document's text, followed by the
        file's images.
    """
    urls = image_urls_of(row)
    heading = f"\n\n[Attachment {number}: {row.name}"
    if row.kind == PromptMedia.Kinds.IMAGE:
        text = f"{heading}, an image of {row.width}×{row.height} pixels]"
    elif urls:
        text = f"{heading}, a scanned document. Its first {len(urls)} pages follow as images.]"
    else:
        parts = document_parts(row.text)
        text = f"{heading}, {FILE_KINDS.get(row.extension, 'a document')}]\n<attachment>\n{document_part(row.text, 1)}\n</attachment>"
        if parts > 1:
            text += f"\n[This is part 1 of {parts} of the document. {OPEN_ATTACHMENT} opens the other parts.]"
    content: list[ChatCompletionContentPartParam] = [text_part(text)]
    for url in urls:
        content.append(image_part(url))
    return content


def message_parts(
    text: str, rows: Sequence[PromptMedia], first_number: int
) -> tuple[list[ChatCompletionContentPartParam], list[PromptChatApiAttachment]]:
    """
    Build the content of a user message that has attachments.

    :param text: The text that the user wrote, which becomes the first content part.
    :param rows: The attached files' rows.
    :param first_number: The number, within the conversation, to assign to the first file.
    :returns: The message's content parts, for the LLM, and the numbered files, for the chat to display.
    """
    content: list[ChatCompletionContentPartParam] = [text_part(text)]
    shown = []
    for number, row in enumerate(rows, start=first_number):
        content.extend(attachment_parts(row, number))
        attachment = attachment_of(row)
        attachment.number = number
        shown.append(attachment)
    return content, shown


__all__ = [
    "attachment_of",
    "attachment_statuses",
    "attachments_to_send",
    "clean_name",
    "content_type_of",
    "document_part",
    "document_parts",
    "extension_of",
    "image_urls_of",
    "message_parts",
    "remove_attachment",
    "upload_attachment",
    "upload_key",
]
