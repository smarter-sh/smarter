"""PromptMedia model for the prompt app: a file of a chat session, which the LLM made or the person attached."""

import secrets

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt

TOKEN_BYTES = 32
"""The random bytes of a file's token, which its url carries: about 43 characters once encoded."""


def new_media_token() -> str:
    """
    Return a new, unguessable token for a file's url.

    :returns: The token, url-safe.
    """
    token = secrets.token_urlsafe(TOKEN_BYTES)
    return token


class PromptMedia(TimestampedModel):
    """
    One file of a chat session.

    It is an image or a recording that the LLM made with a media tool (:mod:`smarter.apps.backoffice.llmtool.media`), or
    a file that the person attached to a message (:mod:`smarter.apps.backoffice.llmtool.attachments`): an image, or a
    document with its text.

    The file is a private object of the platform's storage, at :attr:`object_key`. The chat shows it through Smarter's
    url, ``/chat-media/<token>.<extension>``, which redirects to a url that the storage signs for a few minutes, so
    that the link in the conversation never expires while the conversation exists. The token is what allows it, as a
    signed url's signature does. Deleting the chat session deletes its rows, and a queued task deletes each one's
    object (:mod:`smarter.apps.backoffice.prompt.tasks.media`).
    """

    class Kinds(models.TextChoices):
        """What the file is."""

        IMAGE = "image", "Image"
        SPEECH = "speech", "Speech"
        DOCUMENT = "document", "Document"

    class Statuses(models.TextChoices):
        """Whether the file can be used."""

        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)

    kind = models.CharField(max_length=16, choices=Kinds)

    #: The secret part of the file's url. Example: "kV3...".
    token = models.CharField(max_length=64, unique=True, default=new_media_token)

    #: The file's key in the platform's storage. Example: "chat-media/kV3....png".
    object_key = models.CharField(max_length=1024, blank=True, default="")

    #: The file's MIME type. Example: "image/png".
    content_type = models.CharField(max_length=128)

    #: The file's extension, which ends its url, so that the chat knows an image from a recording. Example: "png".
    extension = models.CharField(max_length=8)

    #: The file's size, in bytes.
    size = models.PositiveIntegerField(default=0)

    #: Whether the person attached the file, rather than the LLM making it.
    is_attachment = models.BooleanField(default=False)

    #: An attached file's name, as the person's device called it. Example: "budget.xlsx".
    name = models.CharField(max_length=255, blank=True, default="")

    #: Whether an attached file could be read.
    status = models.CharField(max_length=16, choices=Statuses, default=Statuses.READY)

    #: Why an attached file could not be read, in words for the person.
    error = models.CharField(max_length=255, blank=True, default="")

    #: The text of an attached document, which the LLM reads.
    text = models.TextField(blank=True, default="")

    #: An image's width, in pixels.
    width = models.PositiveIntegerField(null=True, blank=True)

    #: An image's height, in pixels.
    height = models.PositiveIntegerField(null=True, blank=True)

    #: The scanned PDF that the image is a page of.
    document = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="pages")

    def __str__(self) -> str:
        return f"{self.prompt_id} - {self.kind} - {self.pk}"  # type: ignore[attr-defined]
