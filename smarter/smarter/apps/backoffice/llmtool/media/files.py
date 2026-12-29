"""
The files of the images and recordings that the LLM makes.

The module decides where the files are kept, makes their links, and finds the images that the LLM may change.

A file is saved privately in the platform's storage, at ``chat-media/<token>.<extension>``, and its row
(:class:`~smarter.apps.backoffice.prompt.models.PromptMedia`) is inserted by the worker. Its link,
``/chat-media/<token>.<extension>``, redirects to the file for as long as the row exists
(:class:`~smarter.apps.backoffice.llmtool.views.media.PromptMediaView`). The token is in both, so a tool reads an image
that it made earlier straight from the storage, without waiting for its row.
"""

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Optional

from django.conf import settings

from smarter.apps.backoffice.prompt.models.prompt_media import new_media_token
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib.django.shortcuts import reverse
from smarter.lib.openai.enum import OpenAIMessageKeys

from .calls import MadeMedia, SourceImage

OBJECT_KEY_PREFIX = "chat-media"
"""The folder of the storage that holds the files."""

MEDIA_VIEW_NAME = "prompt_media_view"
"""
The url name of :class:`~smarter.apps.backoffice.llmtool.views.media.PromptMediaView`.

It is ``ConsoleReverseNames.prompt_media`` in :mod:`smarter.urls.console`, which imports the view, so this module
can't import it back.
"""

MEDIA_PATH_PATTERN = re.compile(r"/chat-media/(?P<token>[A-Za-z0-9_-]+)\.(?P<extension>[a-z0-9]+)$")
"""The end of a file's link: its token and its extension."""

DATA_URL_PATTERN = re.compile(r"^data:(?P<content_type>image/(?P<subtype>png|jpeg|webp));base64,(?P<data>.+)$", re.S)
"""
An image that a visitor attached, as the chat sends it: a data url.

A data url holds a file in a url, in this form::

    data:image/png;base64,iVBORw0KGgo...

``image/png`` is the file's MIME type, and the text after ``base64,`` is the file's bytes, in base64.
"""

EXTENSIONS = {"png": "png", "jpeg": "jpg", "webp": "webp"}
"""The extension of each image type that the images api accepts, by the subtype of its MIME type."""


@dataclass
class SavedMedia:
    """A file that was saved, and its link."""

    token: str
    object_key: str
    url: str


def object_key_of(token: str, extension: str) -> str:
    """
    Return the key of a file in the storage.

    :param token: The file's token.
    :param extension: Its extension, e.g. ``png``.
    :returns: e.g. ``chat-media/kV3....png``.
    """
    return f"{OBJECT_KEY_PREFIX}/{token}.{extension}"


def media_url(token: str, extension: str) -> str:
    """
    Return a file's link, which the LLM writes into its answer.

    :param token: The file's token.
    :param extension: Its extension, e.g. ``png``.
    :returns: An absolute url, on the platform's host.
    """
    # a tool call on a deployed LLMClient's own host runs under smarter.urls.llmclients, which has none of the
    # web console's names, so the link is reversed against the console's urlconf.
    path = reverse(MEDIA_VIEW_NAME, urlconf=settings.ROOT_URLCONF, kwargs={"token": token, "extension": extension})
    base_url = smarter_settings.environment_url.rstrip("/")
    return f"{base_url}{path}"


def save_media(prompt_id: int, kind: str, made: MadeMedia) -> SavedMedia:
    """
    Save a file in the storage, and queue its row for the worker.

    :param prompt_id: The id of the Prompt that made it.
    :param kind: ``image`` or ``speech``.
    :param made: The file.
    :returns: Its token, key and link.
    :raises StorageServiceError: If the storage refuses it.
    """
    # imported here, because the queue imports the tasks, which import the prompt app's models.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.prompt.tasks.queue import queue_save_prompt_media

    token = new_media_token()
    object_key = object_key_of(token, made.extension)
    infrastructure.storage.put_object(object_key, made.content, made.content_type)
    queue_save_prompt_media(prompt_id, kind, token, object_key, made.content_type, made.extension, len(made.content))
    url = media_url(token, made.extension)
    saved = SavedMedia(token=token, object_key=object_key, url=url)
    return saved


def image_of_data_url(url: str) -> Optional[SourceImage]:
    """
    Return the image of a data url, as a visitor's attachment holds it.

    :param url: The url.
    :returns: The image, or None if the url isn't a PNG, JPEG or WebP image in base64.
    """
    match = DATA_URL_PATTERN.match(url)
    if match is None:
        return None
    try:
        content = base64.b64decode(match.group("data"), validate=True)
    except (binascii.Error, ValueError):
        return None
    extension = EXTENSIONS[match.group("subtype")]
    image = SourceImage(content=content, content_type=match.group("content_type"), extension=extension)
    return image


def image_of_media_url(url: str) -> Optional[SourceImage]:
    """
    Return an image that a media tool made, from its link.

    :param url: The link.
    :returns: The image, read from the storage, or None if the url isn't a media link of an image.
    :raises StorageServiceError: If the storage can't read it, e.g. it was deleted.
    """
    match = MEDIA_PATH_PATTERN.search(url)
    if match is None:
        return None
    extension = match.group("extension")
    if extension not in EXTENSIONS.values():
        return None
    object_key = object_key_of(match.group("token"), extension)
    content = infrastructure.storage.get_object(object_key)
    content_type = "image/png"
    if extension == "jpg":
        content_type = "image/jpeg"
    if extension == "webp":
        content_type = "image/webp"
    image = SourceImage(content=content, content_type=content_type, extension=extension)
    return image


def attached_image_urls(message: SmarterThreadMessage) -> list[str]:
    """
    Return the urls of the images that a user message carries, in their order.

    :param message: A message of the thread.
    :returns: The urls of its ``image_url`` parts; none for a message of another role, or of text only.
    """
    if role_of(message) != OpenAIMessageKeys.USER_MESSAGE_KEY:
        return []
    content = content_of(message)
    if not isinstance(content, list):
        return []
    urls = []
    for part in content:
        if part.get("type") != "image_url":
            continue
        image_url = part.get("image_url")
        if not isinstance(image_url, dict):
            continue
        url = image_url.get("url")
        if isinstance(url, str):
            urls.append(url)
    return urls


__all__ = [
    "DATA_URL_PATTERN",
    "EXTENSIONS",
    "MEDIA_PATH_PATTERN",
    "MEDIA_VIEW_NAME",
    "OBJECT_KEY_PREFIX",
    "SavedMedia",
    "attached_image_urls",
    "image_of_data_url",
    "image_of_media_url",
    "media_url",
    "object_key_of",
    "save_media",
]
