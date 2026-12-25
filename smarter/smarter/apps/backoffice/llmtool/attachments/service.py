"""
Take a person's files, report whether they are ready, and build the message that they are sent with.

The chat's attachment api (:class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptAttachmentView`) uploads a file
with :func:`upload_attachment`, and asks :func:`attachment_statuses` until the worker has prepared it. The prompt that
sends the message names its files, which the harness reads with :func:`attachments_to_send`, and :func:`message_parts`
writes them into the message.

A file is named by its token, the secret part of its link. A token is accepted only for a file of the same chat session.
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
"""What the LLM reads that a file is, by its extension."""

UNNAMED = "file"
"""The name of a file that has none, e.g. a pasted image."""


def clean_name(name: str) -> str:
    """
    Return a file's name as Smarter keeps it.

    :param name: The name, as the person's browser sent it.
    :returns: The name without its folders, and without characters that would break a header or the LLM's text.
    """
    # Windows separates folders with a backslash.
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    # \x00-\x1f are the control characters, such as a line break.
    cleaned = re.sub(r'[\x00-\x1f\x7f"<>]', "", base).strip()
    stem, extension = os.path.splitext(cleaned)
    shortened = stem[: MAX_NAME_LENGTH - len(extension)] + extension
    return shortened[:MAX_NAME_LENGTH] or UNNAMED


def extension_of(name: str) -> str:
    """
    Return the extension that ends a file's link.

    :param name: The file's name.
    :returns: At most eight lower-case letters and digits, or ``bin`` for a name without an extension.
    """
    extension = os.path.splitext(name)[1].lower()
    letters = re.sub(r"[^a-z0-9]", "", extension)
    return letters[:8] or "bin"


def content_type_of(name: str) -> str:
    """
    Return a document's MIME type, by its name.

    :param name: The file's name.
    :returns: The type, or ``application/octet-stream`` for an unknown one.
    """
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def upload_key(token: str) -> str:
    """
    Return the key of an upload in the storage, before the worker has prepared it.

    :param token: The file's token.
    :returns: e.g. ``chat-uploads/kV3...``.
    """
    return f"{UPLOAD_KEY_PREFIX}/{token}"


def attachment_of(row: PromptMedia) -> PromptChatApiAttachment:
    """
    Return an attached file as the chat reads it.

    :param row: The file's row.
    :returns: Its name, status and link.
    """
    # imported here: the module imports the LLMClient's manifest, which imports the harness that imports this one.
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
    Return the attached files of a chat session that have been prepared, or have failed.

    :param prompt_id: The session's Prompt id.
    :param tokens: The files' tokens.
    :returns: Each file's row, by its token, without its text.
    """
    rows = PromptMedia.objects.filter(prompt_id=prompt_id, is_attachment=True, document=None, token__in=tokens)
    found = {row.token: row for row in rows.defer("text")}
    return found


def upload_attachment(prompt_id: int, upload: Optional[UploadedFile], maximum: int) -> PromptChatApiAttachment:
    """
    Save a file that the person attached, and queue its preparation.

    :param prompt_id: The chat session's Prompt id.
    :param upload: The uploaded file.
    :param maximum: How many files the LLMClient accepts in a conversation.
    :returns: The file, which is being processed.
    :raises AttachmentError: If the file is missing, empty or too large, or the conversation has too many.
    :raises StorageServiceError: If the storage refuses it.
    """
    # imported here, because the queue imports the tasks, which import the prompt app's models.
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
    Return the attached files that the chat asks about.

    :param prompt_id: The chat session's Prompt id.
    :param tokens: The files' tokens.
    :returns: The files, in the same order. One without a row is still being processed.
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
    Delete a file that the person removed from their message before they sent it.

    :param prompt_id: The chat session's Prompt id.
    :param token: The file's token.
    :param thread: The conversation's messages, whose files stay.
    :raises AttachmentError: If the file was sent.
    """
    for message in thread:
        for attachment in attachments_of(message):
            if attachment.get("token") == token:
                raise AttachmentError("The file was already sent.")
    PromptMedia.objects.filter(prompt_id=prompt_id, is_attachment=True, document=None, token=token).delete()


def attachments_to_send(prompt_id: int, tokens: Sequence[str]) -> list[PromptMedia]:
    """
    Return the files that the person sends with a message.

    :param prompt_id: The chat session's Prompt id.
    :param tokens: The files' tokens.
    :returns: Their rows, in the same order.
    :raises AttachmentError: If there are too many, or one isn't ready.
    """
    # dict.fromkeys() keeps the order, and drops a token that is repeated.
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
    Return the links of the images that the LLM sees of an attached file.

    :param row: The file's row.
    :returns: An image's link, or those of a scanned PDF's pages; none for a document with text.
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
    Return how many parts a document's text has.

    :param text: The text.
    :returns: The number of parts of :data:`~.const.DOCUMENT_PART_CHARACTERS` characters.
    """
    # math.ceil() rounds up, so that the last, shorter part counts.
    return math.ceil(len(text) / DOCUMENT_PART_CHARACTERS)


def document_part(text: str, part: int) -> str:
    """
    Return a part of a document's text.

    :param text: The text.
    :param part: Which part, counting from 1.
    :returns: The part's text.
    """
    start = (part - 1) * DOCUMENT_PART_CHARACTERS
    return text[start : start + DOCUMENT_PART_CHARACTERS]


def attachment_parts(row: PromptMedia, number: int) -> list[ChatCompletionContentPartParam]:
    """
    Return an attached file as the parts of the person's message.

    :param row: The file's row.
    :param number: Its number in the conversation, by which the LLM opens it again.
    :returns: A text that names the file, with a document's text, and the file's images.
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
    Return a person's message with its attached files.

    :param text: What the person wrote, which is the first part.
    :param rows: The files.
    :param first_number: The number of the first file in the conversation.
    :returns: The message's parts, for the LLM, and the files, for the chat to show.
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
