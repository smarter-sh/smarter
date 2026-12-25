"""
Select the attached images to include in each request to the LLM, and embed their data.

Every request to the LLM contains the whole conversation, and incurs the token cost of its images again. A request
therefore includes only the images of the last :data:`~.const.RECENT_USER_MESSAGES` user messages, and replaces older
ones with a short note (:func:`older_images_as_notes`). The LLM can reopen an older image with the
``smarter_attachment_open`` tool. The image is then sent in a user message that follows the tool's result
(:func:`with_opened_images`), because providers accept images only in user messages.

The conversation's thread stores a link to each image rather than its data. :func:`with_image_data` replaces the links
with the image data immediately before a request is sent, because a provider cannot fetch a link from a private
installation. The data is cached in Redis for :data:`IMAGE_CACHE_SECONDS`, since every request of a prompt resends it.

The functions that transform messages return new lists, and never modify the thread.
"""

import base64
from collections.abc import Sequence
from typing import Union, cast

from cache_results import cache_results
from openai.types.chat import (
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartParam,
)
from pydantic import BaseModel, Field, ValidationError

from smarter.apps.backoffice.prompt.models.prompt_media import PromptMedia
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    with_content,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, text_part, user_message

from .const import (
    MEDIA_PATH,
    OLD_IMAGE_TEXT,
    OPEN_ATTACHMENT,
    RECENT_USER_MESSAGES,
    UNAVAILABLE_IMAGE_TEXT,
    UNREADABLE_IMAGE_TEXT,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

IMAGE_CACHE_SECONDS = 3600
"""The time, in seconds, for which an image's data is cached in Redis.

The cache is shared by all pods, so it serves the conversation's later requests regardless of which pod handles them.
"""


class OpenedAttachment(BaseModel):
    """The result of a call to the :data:`~.const.OPEN_ATTACHMENT` tool."""

    status: str = Field(description="opened, or invalid.")
    attachment: int = Field(default=0, description="The attachment's number.")
    name: str = Field(default="", description="The file's name.")
    text: str = Field(default="", description="A document's text, or a part of it.")
    part: int = Field(default=0, description="Which part of a long document's text this is, counting from 1.")
    parts: int = Field(default=0, description="How many parts the text has.")
    images: list[str] = Field(default_factory=list, description="The images, which the next message shows.")
    message: str = Field(default="", description="What went wrong, or what to do next.")


def image_part(url: str) -> ChatCompletionContentPartImageParam:
    """
    Create an image content part.

    :param url: The image's url: either a link or a data url.
    :returns: The content part.
    """
    part = ChatCompletionContentPartImageParam(type="image_url", image_url={"url": url})
    return part


def image_url_of(part: object) -> str:
    """
    Return the url of an image content part.

    :param part: A content part of any type.
    :returns: The url, or an empty string if the part is not an image.
    """
    if not isinstance(part, dict) or part.get("type") != "image_url":
        return ""
    image_url = part.get("image_url")
    if not isinstance(image_url, dict):
        return ""
    return str(image_url.get("url") or "")


def has_images(messages: Sequence[object]) -> bool:
    """
    Return whether any of a request's messages contains an image.

    :param messages: The request's messages.
    :returns: True if at least one message has an image content part.
    """
    for message in messages:
        content = content_of(cast(SmarterThreadMessage, message))
        if not isinstance(content, list):
            continue
        for part in content:
            if image_url_of(part):
                return True
    return False


def with_images_replaced(message: SmarterThreadMessage, text: str) -> SmarterThreadMessage:
    """
    Replace each image in a message with a text.

    :param message: The message.
    :param text: The replacement text.
    :returns: A modified copy, or the original message if it contains no images.
    """
    content = content_of(message)
    if not isinstance(content, list):
        return message
    parts: list[ChatCompletionContentPartParam] = []
    replaced = False
    for part in content:
        if image_url_of(part):
            parts.append(text_part(text))
            replaced = True
            continue
        parts.append(cast(ChatCompletionContentPartParam, part))
    if not replaced:
        return message
    return with_content(message, parts)


def recent_start(messages: Sequence[SmarterThreadMessage]) -> int:
    """
    Return the index at which the last :data:`~.const.RECENT_USER_MESSAGES` user messages begin.

    :param messages: The conversation's messages.
    :returns: The index of the oldest of those user messages, or 0 if the conversation has fewer.
    """
    seen = 0
    # range(len(messages) - 1, -1, -1) iterates backward, from the last index to 0.
    for index in range(len(messages) - 1, -1, -1):
        if role_of(messages[index]) != OpenAIMessageKeys.USER_MESSAGE_KEY:
            continue
        seen += 1
        if seen == RECENT_USER_MESSAGES:
            return index
    return 0


def older_images_as_notes(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Replace the images of a conversation's older messages with a note.

    :param messages: The conversation's messages.
    :returns: The messages, of which only those from :func:`recent_start` onward retain their images.
    """
    start = recent_start(messages)
    retval: list[SmarterThreadMessage] = []
    for index, message in enumerate(messages):
        if index < start:
            message = with_images_replaced(message, OLD_IMAGE_TEXT)
        retval.append(message)
    return retval


def opened_attachment_of(message: SmarterThreadMessage) -> Union[OpenedAttachment, None]:
    """
    Parse the result of a call to the :data:`~.const.OPEN_ATTACHMENT` tool.

    :param message: Any message of the conversation.
    :returns: The opened attachment, or None if the message is not a result of that tool or can no longer be parsed.
    """
    if role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
        return None
    if message.get(OpenAIMessageKeys.MESSAGE_NAME_KEY) != OPEN_ATTACHMENT:
        return None
    try:
        opened = OpenedAttachment.model_validate_json(content_text(content_of(message)))
    except ValidationError:
        # compaction or a guardrail may have replaced the result with plain text.
        return None
    return opened


def opened_images_message(opened: Sequence[OpenedAttachment]) -> SmarterThreadMessage:
    """
    Create the message that presents reopened images to the LLM.

    :param opened: The opened attachments, each with its images.
    :returns: A user message, whose text states that Smarter, rather than the user, is providing the images.
    """
    parts: list[ChatCompletionContentPartParam] = []
    for attachment in opened:
        parts.append(text_part(f"[Smarter shows attachment {attachment.attachment}, which you opened:]"))
        for url in attachment.images:
            parts.append(image_part(url))
    message = user_message(parts)
    return message


def with_opened_images(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Insert the images that the LLM reopened after the results of the corresponding tool calls.

    Images that were opened before the most recent user messages (:func:`recent_start`) are omitted.

    :param messages: The conversation's messages, in which every tool call is followed by its result.
    :returns: The messages, including the inserted user messages.
    """
    start = recent_start(messages)
    retval: list[SmarterThreadMessage] = []
    waiting: list[OpenedAttachment] = []
    for index, message in enumerate(messages):
        if waiting and role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            # insert the images only after the round's last tool result, because no message may separate the results.
            retval.append(opened_images_message(waiting))
            waiting = []
        retval.append(message)
        if index < start:
            continue
        opened = opened_attachment_of(message)
        if opened is not None and opened.images:
            waiting.append(opened)
    if waiting:
        retval.append(opened_images_message(waiting))
    return retval


@cache_results(timeout=IMAGE_CACHE_SECONDS)
def stored_data_url(media_id: int) -> str:
    """
    Return an attached image as a data url, from the cache or from storage.

    An image's contents never change, so a cached value cannot become stale. Deleting the image's row invalidates its
    cache entry (:func:`~smarter.apps.backoffice.prompt.receivers.handle_prompt_media_deleted`). Errors are not cached.

    :param media_id: The id of the image's :class:`~smarter.apps.backoffice.prompt.models.PromptMedia` row.
    :returns: The data url, e.g. ``data:image/png;base64,iVBORw0KGgo...``.
    :raises StorageServiceError: If the image cannot be read from storage.
    """
    media = PromptMedia.objects.only("object_key", "content_type").get(pk=media_id)
    content = infrastructure.storage.get_object(media.object_key)
    data = base64.b64encode(content).decode("ascii")
    return f"data:{media.content_type};base64,{data}"


def data_url_of(url: str) -> str:
    """
    Convert the link to an attached image to a data url.

    :param url: The link, in the format ``.../chat-media/<token>.<extension>``.
    :returns: The data url.
    :raises LookupError: If the link does not refer to an existing image.
    :raises StorageServiceError: If the image cannot be read from storage.
    """
    filename = url.rsplit("/", 1)[-1]
    token = filename.split(".", 1)[0]
    images = PromptMedia.objects.filter(token=token, kind=PromptMedia.Kinds.IMAGE)
    # key the cache by id rather than by token, because cache keys are logged and the token is secret.
    media_id = images.values_list("pk", flat=True).first()
    if media_id is None:
        raise LookupError("The link names no image.")
    return stored_data_url(media_id)


def with_image_data(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Replace each link to an attached image with the image's data.

    Images from other sources are left unchanged.

    :param messages: The request's messages.
    :returns: The messages. An image that cannot be loaded is replaced with :data:`~.const.UNAVAILABLE_IMAGE_TEXT`.
    """
    retval: list[SmarterThreadMessage] = []
    for message in messages:
        content = content_of(message)
        if not isinstance(content, list) or not has_images([message]):
            retval.append(message)
            continue
        parts: list[ChatCompletionContentPartParam] = []
        for part in content:
            url = image_url_of(part)
            if MEDIA_PATH not in url or url.startswith("data:"):
                parts.append(cast(ChatCompletionContentPartParam, part))
                continue
            try:
                parts.append(image_part(data_url_of(url)))
            except Exception as e:  # pylint: disable=broad-exception-caught
                # if storage is unavailable, send the request without the image, rather than fail the prompt.
                logger.warning("an attached image can't be loaded: %s", type(e).__name__)
                parts.append(text_part(UNAVAILABLE_IMAGE_TEXT))
        retval.append(with_content(message, parts))
    return retval


def without_images(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Replace every image in a request, for a model that does not accept image input.

    :param messages: The request's messages.
    :returns: The messages, with :data:`~.const.UNREADABLE_IMAGE_TEXT` in place of each image.
    """
    retval = [with_images_replaced(message, UNREADABLE_IMAGE_TEXT) for message in messages]
    return retval


__all__ = [
    "OpenedAttachment",
    "data_url_of",
    "has_images",
    "image_part",
    "older_images_as_notes",
    "opened_attachment_of",
    "stored_data_url",
    "with_image_data",
    "with_opened_images",
    "without_images",
]
