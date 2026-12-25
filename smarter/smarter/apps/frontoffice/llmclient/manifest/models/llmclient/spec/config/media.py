"""
Smarter API Manifest - LLMClient.spec.config.media.

Images, speech, transcription and attachments. ``images`` lets the LLM create an image, or edit one that the person uploaded or
that it created earlier; ``speech`` lets it read a text aloud; ``transcription`` adds a microphone to the chat,
whose recording Smarter turns into the text of the person's message; and ``attachments`` lets the person attach files,
which the LLM sees or reads. The manifest chooses each one's provider, model
and settings, e.g. an image's size or the voice, and the LLM writes only what to draw or what to say. See
:mod:`smarter.apps.backoffice.llmtool.media` and :mod:`smarter.apps.backoffice.llmtool.attachments`.

The files are kept privately, with the conversation that made them, and the chat shows them through urls that
Smarter answers. Each call is charged to the LLMClient, by its tokens, so the LLMClient's budgets apply to it.
"""

import os
from typing import ClassVar, Literal, Optional

from pydantic import Field, model_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"

DEFAULT_IMAGE_MODEL = "gpt-image-2"
"""The model that creates and edits images, unless the manifest names another."""

DEFAULT_SPEECH_MODEL = "gpt-audio-mini"
"""The model that reads a text aloud, unless the manifest names another: a chat model that answers with audio."""

DEFAULT_TRANSCRIPTION_MODEL = "gpt-transcribe"
"""The model that turns the person's recording into text, unless the manifest names another."""

DEFAULT_VOICE = "alloy"
"""The voice that reads a text aloud, unless the manifest names another."""

DEFAULT_MAXIMUM_PER_CONVERSATION = 3
"""How many images and recordings the LLM may make in one conversation, unless the manifest says otherwise."""

MAXIMUM_MAXIMUM_PER_CONVERSATION = 20
"""The most images and recordings that a manifest may let the LLM make in one conversation."""

DEFAULT_ATTACHMENTS_PER_CONVERSATION = 50
"""How many files the person may attach in one conversation, unless the manifest says otherwise."""

MAXIMUM_ATTACHMENTS_PER_CONVERSATION = 200
"""The most files that a manifest may let the person attach in one conversation."""

MAXIMUM_NAME_LENGTH = 255
"""The longest name of a provider, a model or a voice."""

ImageSize = Literal["auto", "1024x1024", "1536x1024", "1024x1536"]
"""The sizes of an image: square, landscape, portrait, or the model's choice."""

ImageQuality = Literal["auto", "low", "medium", "high"]
"""The qualities of an image.

A higher quality takes longer, and costs more tokens.
"""


class SAMLLMClientSpecConfigMediaImages(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.media.images.

    Example::

        images:
          model: gpt-image-2
          size: 1024x1024
          quality: low
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.images"

    provider: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.provider[str]. Optional. The Provider that creates the images, one that speaks "
            "OpenAI's api. The LLMClient's own provider by default. Example: 'openai'."
        ),
    )
    model: str = Field(
        default=DEFAULT_IMAGE_MODEL,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.model[str]. Optional. The image model, one that the provider lists. "
            f"Example: '{DEFAULT_IMAGE_MODEL}'."
        ),
    )
    size: ImageSize = Field(
        default="1024x1024",
        description=(
            f"{class_identifier}.size[str]. Optional. The size of every image: 1024x1024, 1536x1024 (landscape), "
            "1024x1536 (portrait), or auto, the model's choice. Example: '1024x1024'."
        ),
    )
    quality: ImageQuality = Field(
        default="low",
        description=(
            f"{class_identifier}.quality[str]. Optional. The quality of every image: low, medium, high, or auto. "
            "A higher quality takes longer, and costs more. Example: 'low'."
        ),
    )


class SAMLLMClientSpecConfigMediaSpeech(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.media.speech.

    Example::

        speech:
          model: gpt-audio-mini
          voice: alloy
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.speech"

    provider: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.provider[str]. Optional. The Provider that reads the texts aloud, one that speaks "
            "OpenAI's api. The LLMClient's own provider by default. Example: 'openai'."
        ),
    )
    model: str = Field(
        default=DEFAULT_SPEECH_MODEL,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.model[str]. Optional. A chat model that answers with audio, one that the provider "
            f"lists. Example: '{DEFAULT_SPEECH_MODEL}'."
        ),
    )
    voice: str = Field(
        default=DEFAULT_VOICE,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.voice[str]. Optional. The voice, one of the model's. Example: '{DEFAULT_VOICE}'."
        ),
    )


class SAMLLMClientSpecConfigMediaTranscription(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.media.transcription.

    It adds a microphone to the chat. The person's recording is turned into text, which they can read and change
    before they send it.

    Example::

        transcription:
          model: gpt-transcribe
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.transcription"

    provider: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.provider[str]. Optional. The Provider that transcribes the recordings, one that "
            "speaks OpenAI's api. The LLMClient's own provider by default. Example: 'openai'."
        ),
    )
    model: str = Field(
        default=DEFAULT_TRANSCRIPTION_MODEL,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            f"{class_identifier}.model[str]. Optional. The transcription model, one that the provider lists. "
            f"Example: '{DEFAULT_TRANSCRIPTION_MODEL}'."
        ),
    )


class SAMLLMClientSpecConfigMediaAttachments(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.media.attachments.

    It lets the person attach files to their messages. The LLM sees an image, which takes a model that reads images, and
    reads the text of a document: a PDF, an office document, an email, or any file of text, e.g. a CSV, SQL or Python
    file. With ``transcription``, it also reads what is said in a recording.

    Example::

        attachments:
          maxPerConversation: 50
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.attachments"

    maxPerConversation: int = Field(
        default=DEFAULT_ATTACHMENTS_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_ATTACHMENTS_PER_CONVERSATION,
        description=(
            f"{class_identifier}.maxPerConversation[int]. Optional. How many files the person may attach in one "
            f"conversation. {DEFAULT_ATTACHMENTS_PER_CONVERSATION} by default, at most "
            f"{MAXIMUM_ATTACHMENTS_PER_CONVERSATION}. Example: 50."
        ),
    )


class SAMLLMClientSpecConfigMedia(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.media.

    Example::

        media:
          images:
            size: 1024x1024
            quality: low
          speech:
            voice: alloy
          transcription: {}
          attachments: {}
          maxPerConversation: 3
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    images: Optional[SAMLLMClientSpecConfigMediaImages] = Field(
        default=None,
        description=(
            f"{class_identifier}.images[object]. Optional. Lets the LLM create an image, or edit an image that the "
            "person uploaded or that it created, from a description that it writes."
        ),
    )
    speech: Optional[SAMLLMClientSpecConfigMediaSpeech] = Field(
        default=None,
        description=(
            f"{class_identifier}.speech[object]. Optional. Lets the LLM read a text that it writes aloud, as a "
            "recording that the chat plays."
        ),
    )
    transcription: Optional[SAMLLMClientSpecConfigMediaTranscription] = Field(
        default=None,
        description=(
            f"{class_identifier}.transcription[object]. Optional. Adds a microphone to the chat, whose recording "
            "becomes the text of the person's message."
        ),
    )
    attachments: Optional[SAMLLMClientSpecConfigMediaAttachments] = Field(
        default=None,
        description=(
            f"{class_identifier}.attachments[object]. Optional. Lets the person attach files to their messages: "
            "images, which the LLM sees, and documents and recordings, whose text it reads."
        ),
    )
    maxPerConversation: int = Field(
        default=DEFAULT_MAXIMUM_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_MAXIMUM_PER_CONVERSATION,
        description=(
            f"{class_identifier}.maxPerConversation[int]. Optional. How many images and recordings the LLM may make "
            f"in one conversation, of every kind together. A call past it is refused. Transcriptions and attachments don't count. "
            f"{DEFAULT_MAXIMUM_PER_CONVERSATION} by default, at most {MAXIMUM_MAXIMUM_PER_CONVERSATION}. Example: 5."
        ),
    )

    @model_validator(mode="after")
    def validate_something(self) -> "SAMLLMClientSpecConfigMedia":
        """
        Reject a media block that turns nothing on.

        :raises ValueError: If it has none of ``images``, ``speech``, ``transcription`` and ``attachments``.
        """
        kinds = (self.images, self.speech, self.transcription, self.attachments)
        if all(kind is None for kind in kinds):
            raise ValueError("media needs at least one of images, speech, transcription and attachments")
        return self


__all__ = [
    "DEFAULT_ATTACHMENTS_PER_CONVERSATION",
    "DEFAULT_IMAGE_MODEL",
    "DEFAULT_MAXIMUM_PER_CONVERSATION",
    "DEFAULT_SPEECH_MODEL",
    "DEFAULT_TRANSCRIPTION_MODEL",
    "DEFAULT_VOICE",
    "MAXIMUM_ATTACHMENTS_PER_CONVERSATION",
    "MAXIMUM_MAXIMUM_PER_CONVERSATION",
    "MAXIMUM_NAME_LENGTH",
    "ImageQuality",
    "ImageSize",
    "SAMLLMClientSpecConfigMedia",
    "SAMLLMClientSpecConfigMediaAttachments",
    "SAMLLMClientSpecConfigMediaImages",
    "SAMLLMClientSpecConfigMediaSpeech",
    "SAMLLMClientSpecConfigMediaTranscription",
]
