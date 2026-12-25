"""
The attached images that each request shows the LLM.

A conversation is sent to the LLM again with every request, and an image costs its tokens each time. So a request shows
the images of the person's last :data:`~.const.RECENT_USER_MESSAGES` messages, and a short note in place of the older
ones (:func:`older_images_as_notes`). The LLM can open one of those again with its tool, and the image follows the tool's
result (:func:`with_opened_images`), because the providers accept images in a person's message only.

The thread holds a link to each image. :func:`with_image_data` replaces the links with the images themselves just before
a request is sent, because a provider can't open a link to a private installation. Redis keeps an image for an hour, since
every request of a prompt sends it again.

Each function returns new messages, and leaves the thread as it is.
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
"""How long an image stays in Redis, for the conversation's next requests, whichever pod answers them."""


class OpenedAttachment(BaseModel):
    """What :data:`~.const.OPEN_ATTACHMENT` answers."""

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
    Return an image part of a message's content.

    :param url: The image's url: a link, or a data url.
    :returns: The part.
    """
    part = ChatCompletionContentPartImageParam(type="image_url", image_url={"url": url})
    return part


def image_url_of(part: object) -> str:
    """
    Return the url of a content part.

    :param part: The part.
    :returns: An image part's url, or an empty string for any other part.
    """
    if not isinstance(part, dict) or part.get("type") != "image_url":
        return ""
    image_url = part.get("image_url")
    if not isinstance(image_url, dict):
        return ""
    return str(image_url.get("url") or "")


def has_images(messages: Sequence[object]) -> bool:
    """
    Return whether a request shows the LLM an image.

    :param messages: The request's messages.
    :returns: True if a message has an image part.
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
    Return a message with a text in place of each of its images.

    :param message: The message.
    :param text: The text.
    :returns: A copy, or the message itself if it has no images.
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
    Return where the person's last :data:`~.const.RECENT_USER_MESSAGES` messages begin.

    :param messages: The conversation's messages.
    :returns: The index of the oldest of them, or 0 for a conversation with fewer.
    """
    seen = 0
    # range(len(messages) - 1, -1, -1) counts down from the last message's index to 0, the first's.
    for index in range(len(messages) - 1, -1, -1):
        if role_of(messages[index]) != OpenAIMessageKeys.USER_MESSAGE_KEY:
            continue
        seen += 1
        if seen == RECENT_USER_MESSAGES:
            return index
    return 0


def older_images_as_notes(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Return a conversation with a note in place of each image of its older messages.

    :param messages: The conversation's messages.
    :returns: The messages, of which only the recent ones show their images.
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
    Return the attachment that a tool's result opened.

    :param message: A message of the conversation.
    :returns: The answer of :data:`~.const.OPEN_ATTACHMENT`, or None for any other message.
    """
    if role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
        return None
    if message.get(OpenAIMessageKeys.MESSAGE_NAME_KEY) != OPEN_ATTACHMENT:
        return None
    try:
        opened = OpenedAttachment.model_validate_json(content_text(content_of(message)))
    except ValidationError:
        # a compaction, or a guardrail, may have replaced the result with a text.
        return None
    return opened


def opened_images_message(opened: Sequence[OpenedAttachment]) -> SmarterThreadMessage:
    """
    Return the message that shows the LLM the images that it opened.

    :param opened: The attachments, each with its images.
    :returns: A person's message, whose text says that Smarter sent it.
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
    Return a conversation in which the images that the LLM opened follow the results of its tool calls.

    :param messages: The conversation's messages, of which every tool call is followed by its result.
    :returns: The messages. Images that were opened before the person's recent messages are left out.
    """
    start = recent_start(messages)
    retval: list[SmarterThreadMessage] = []
    waiting: list[OpenedAttachment] = []
    for index, message in enumerate(messages):
        if waiting and role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            # the last result of the round is in, and nothing may stand between two results.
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
    Return an attached image as a data url, from the storage or the cache.

    A file's contents never change. Deleting its row removes it from the cache
    (:func:`~smarter.apps.backoffice.prompt.receivers.handle_prompt_media_deleted`). An error isn't cached.

    :param media_id: The id of the image's :class:`~smarter.apps.backoffice.prompt.models.PromptMedia`.
    :returns: e.g. ``data:image/png;base64,iVBORw0KGgo...``.
    :raises StorageServiceError: If the storage can't read it.
    """
    media = PromptMedia.objects.only("object_key", "content_type").get(pk=media_id)
    content = infrastructure.storage.get_object(media.object_key)
    data = base64.b64encode(content).decode("ascii")
    return f"data:{media.content_type};base64,{data}"


def data_url_of(url: str) -> str:
    """
    Return an attached image as a data url, from its link.

    :param url: The link, ``.../chat-media/<token>.<extension>``.
    :returns: The data url.
    :raises LookupError: If the link names no image.
    :raises StorageServiceError: If the storage can't read it.
    """
    filename = url.rsplit("/", 1)[-1]
    token = filename.split(".", 1)[0]
    images = PromptMedia.objects.filter(token=token, kind=PromptMedia.Kinds.IMAGE)
    # the id, rather than the token, is the cache's key, because the cache's log shows its keys.
    media_id = images.values_list("pk", flat=True).first()
    if media_id is None:
        raise LookupError("The link names no image.")
    return stored_data_url(media_id)


def with_image_data(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Return a request's messages with each of Smarter's links to an image replaced by the image.

    :param messages: The request's messages.
    :returns: The messages, with a text in place of an image that can't be loaded.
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
                # the storage may be down: the LLM answers without the image, rather than not at all.
                logger.warning("an attached image can't be loaded: %s", type(e).__name__)
                parts.append(text_part(UNAVAILABLE_IMAGE_TEXT))
        retval.append(with_content(message, parts))
    return retval


def without_images(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Return a request's messages for a model that can't read images.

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
