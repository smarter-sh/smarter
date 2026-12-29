"""
The ``spec.config.media`` section of an LLMClient manifest.

It enables up to four features:

- ``images``: the LLM creates images, and edits those that the person uploaded or that it created.
- ``speech``: the LLM creates a recording of a text that it writes.
- ``transcription``: the chat has a microphone, and Smarter transcribes the recording into the person's message.
- ``attachments``: the person attaches files, which the LLM sees or reads.

The manifest determines the provider, the model and settings such as the size of an image or the voice, and the LLM
writes only the description of the image or the text to speak. See :mod:`smarter.apps.backoffice.llmtool.media` and
:mod:`smarter.apps.backoffice.llmtool.attachments`.

The files are stored privately, with the conversation that they belong to, and Smarter serves them to the chat. Each
call is billed to the LLMClient by its tokens, and its budgets apply.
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
"""The name of this section in the models' error messages."""

DEFAULT_IMAGE_MODEL = "gpt-image-2"
"""The default model that creates and edits images."""

DEFAULT_SPEECH_MODEL = "gpt-audio-mini"
"""The default model that converts text to speech, which is a chat model that answers with audio."""

DEFAULT_TRANSCRIPTION_MODEL = "gpt-transcribe"
"""The default model that transcribes the person's recordings."""

DEFAULT_VOICE = "alloy"
"""The default voice of the speech model."""

DEFAULT_MAXIMUM_PER_CONVERSATION = 3
"""The default maximum number of images and recordings that the LLM may create in one conversation."""

MAXIMUM_MAXIMUM_PER_CONVERSATION = 20
"""The largest value that a manifest may set as ``maxPerConversation``."""

DEFAULT_ATTACHMENTS_PER_CONVERSATION = 50
"""The default maximum number of files that the person may attach in one conversation."""

MAXIMUM_ATTACHMENTS_PER_CONVERSATION = 200
"""The largest value that a manifest may set as ``attachments.maxPerConversation``."""

MAXIMUM_NAME_LENGTH = 255
"""The maximum length of the name of a provider, a model or a voice, in characters."""

ImageSize = Literal["auto", "1024x1024", "1536x1024", "1024x1536"]
"""The sizes of an image, in pixels: square, landscape or portrait.

The model chooses one if it is ``auto``.
"""

ImageQuality = Literal["auto", "low", "medium", "high"]
"""
The qualities of an image.

An image of a higher quality takes longer to create, and uses more tokens. The model chooses one if it is ``auto``.
"""


class SAMLLMClientSpecConfigMediaImages(AbstractSAMSpecBase):
    """
    The model, size and quality of the images that the LLM creates.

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
            "The Provider that creates the images, one that speaks "
            "OpenAI's api. The LLMClient's own provider by default. Example: 'openai'."
        ),
    )
    model: str = Field(
        default=DEFAULT_IMAGE_MODEL,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=("The image model, one that the provider lists. " f"Example: '{DEFAULT_IMAGE_MODEL}'."),
    )
    size: ImageSize = Field(
        default="1024x1024",
        description=(
            "The size of every image: 1024x1024, 1536x1024 (landscape), "
            "1024x1536 (portrait), or auto, the model's choice. Example: '1024x1024'."
        ),
    )
    quality: ImageQuality = Field(
        default="low",
        description=(
            "The quality of every image: low, medium, high, or auto. "
            "A higher quality takes longer, and costs more. Example: 'low'."
        ),
    )


class SAMLLMClientSpecConfigMediaSpeech(AbstractSAMSpecBase):
    """
    The model and voice that read a text aloud.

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
            "The Provider that reads the texts aloud, one that speaks "
            "OpenAI's api. The LLMClient's own provider by default. Example: 'openai'."
        ),
    )
    model: str = Field(
        default=DEFAULT_SPEECH_MODEL,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            "A chat model that answers with audio, one that the provider " f"lists. Example: '{DEFAULT_SPEECH_MODEL}'."
        ),
    )
    voice: str = Field(
        default=DEFAULT_VOICE,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(f"The voice, one of the model's. Example: '{DEFAULT_VOICE}'."),
    )


class SAMLLMClientSpecConfigMediaTranscription(AbstractSAMSpecBase):
    """
    The model that converts a person's speech to text.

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
            "The Provider that transcribes the recordings, one that "
            "speaks OpenAI's api. The LLMClient's own provider by default. Example: 'openai'."
        ),
    )
    model: str = Field(
        default=DEFAULT_TRANSCRIPTION_MODEL,
        min_length=1,
        max_length=MAXIMUM_NAME_LENGTH,
        description=(
            "The transcription model, one that the provider lists. " f"Example: '{DEFAULT_TRANSCRIPTION_MODEL}'."
        ),
    )


class SAMLLMClientSpecConfigMediaAttachments(AbstractSAMSpecBase):
    """
    The files that a person can attach to a message.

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
            "How many files the person may attach in one "
            f"conversation. {DEFAULT_ATTACHMENTS_PER_CONVERSATION} by default, at most "
            f"{MAXIMUM_ATTACHMENTS_PER_CONVERSATION}. Example: 50."
        ),
    )


class SAMLLMClientSpecConfigMedia(AbstractSAMSpecBase):
    """
    The images, speech, transcription and attachments of a chat.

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
            "Lets the LLM create an image, or edit an image that the "
            "person uploaded or that it created, from a description that it writes."
        ),
    )
    speech: Optional[SAMLLMClientSpecConfigMediaSpeech] = Field(
        default=None,
        description=("Lets the LLM read a text that it writes aloud, as a " "recording that the chat plays."),
    )
    transcription: Optional[SAMLLMClientSpecConfigMediaTranscription] = Field(
        default=None,
        description=("Adds a microphone to the chat, whose recording " "becomes the text of the person's message."),
    )
    attachments: Optional[SAMLLMClientSpecConfigMediaAttachments] = Field(
        default=None,
        description=(
            "Lets the person attach files to their messages: "
            "images, which the LLM sees, and documents and recordings, whose text it reads."
        ),
    )
    maxPerConversation: int = Field(
        default=DEFAULT_MAXIMUM_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_MAXIMUM_PER_CONVERSATION,
        description=(
            "How many images and recordings the LLM may make "
            f"in one conversation, of every kind together. A call past it is refused. Transcriptions and attachments don't count. "
            f"{DEFAULT_MAXIMUM_PER_CONVERSATION} by default, at most {MAXIMUM_MAXIMUM_PER_CONVERSATION}. Example: 5."
        ),
    )

    @model_validator(mode="after")
    def validate_something(self) -> "SAMLLMClientSpecConfigMedia":
        """
        Reject a section that enables none of the features.

        :returns: The section, unchanged.
        :raises ValueError: If ``images``, ``speech``, ``transcription`` and ``attachments`` are all missing.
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
