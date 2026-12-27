"""
The calls to a Provider that make an image or a recording.

Each call sends what the LLM wrote, with the model and settings that the manifest chose, and returns the file and
the tokens that the Provider reports, which the toolkit charges. They never log what they send or receive: it is
text that a person or the LLM wrote, and a file made from it.

- An image is made by the images api's ``generate``, or ``edit`` for a change to an image of the conversation.
- Speech is made by chat completions with audio output, e.g. with ``gpt-audio-mini``: OpenAI retires its speech
  endpoint's models, and the new ones speak only over chat completions or its realtime api.
- A transcription, of what a person said into the chat's microphone, is made by the audio api's ``transcriptions``.
"""

import base64
from dataclasses import dataclass
from typing import Literal, Optional

import openai
from openai.types.chat import ChatCompletionAudioParam, ChatCompletionMessageParam

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    SAMLLMClientSpecConfigMediaImages,
    SAMLLMClientSpecConfigMediaSpeech,
    SAMLLMClientSpecConfigMediaTranscription,
)
from smarter.lib.openai.messages import system_message, user_message

IMAGE_CONTENT_TYPE = "image/png"
"""The content type of a generated image."""

IMAGE_EXTENSION: Literal["png"] = "png"
"""The file extension of a generated image, and the format that is asked of the Provider."""

SPEECH_CONTENT_TYPE = "audio/mpeg"
"""The content type of generated speech."""

SPEECH_EXTENSION: Literal["mp3"] = "mp3"
"""The file extension of generated speech, and the format that is asked of the Provider."""

SPEECH_MODALITIES: list[Literal["text", "audio"]] = ["text", "audio"]
"""What a speech request asks the model for: the text that it reads, and its recording."""

SPEECH_INSTRUCTIONS = "Read the user's text aloud, word for word. Say nothing else."
"""The system message of a speech request, so that the model reads the text, rather than answering it."""


class MediaCallError(Exception):
    """A Provider answered a media request without the file."""


@dataclass
class MadeMedia:
    """A file that a Provider made, and the tokens that it used."""

    content: bytes
    content_type: str
    extension: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class SourceImage:
    """An image of the conversation, which the LLM asked to change."""

    content: bytes
    content_type: str
    extension: str


@dataclass
class Transcript:
    """What a person said, as a transcription model wrote it, and what it used."""

    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    seconds: float = 0.0


def image_of(response: openai.types.ImagesResponse) -> MadeMedia:
    """
    Return the image of an images api answer, and its usage.

    :param response: The answer.
    :returns: The image, as PNG.
    :raises MediaCallError: If the answer has no image.
    """
    if not response.data:
        raise MediaCallError("the provider returned no image.")
    encoded: Optional[str] = response.data[0].b64_json
    if not encoded:
        raise MediaCallError("the provider returned no image.")
    content = base64.b64decode(encoded)
    made = MadeMedia(content=content, content_type=IMAGE_CONTENT_TYPE, extension=IMAGE_EXTENSION)
    usage = response.usage
    if usage is not None:
        made.prompt_tokens = usage.input_tokens
        made.completion_tokens = usage.output_tokens
        made.total_tokens = usage.total_tokens
    return made


def create_image(client: openai.OpenAI, settings: SAMLLMClientSpecConfigMediaImages, prompt: str) -> MadeMedia:
    """
    Make an image from a description.

    :param client: The Provider's client.
    :param settings: The manifest's ``spec.config.media.images``.
    :param prompt: The description that the LLM wrote.
    :returns: The image.
    :raises openai.OpenAIError: If the Provider refuses or fails the request.
    :raises MediaCallError: If its answer has no image.
    """
    response = client.images.generate(
        model=settings.model,
        prompt=prompt,
        size=settings.size,
        quality=settings.quality,
        output_format=IMAGE_EXTENSION,
        n=1,
    )
    made = image_of(response)
    return made


def edit_image(
    client: openai.OpenAI, settings: SAMLLMClientSpecConfigMediaImages, image: SourceImage, prompt: str
) -> MadeMedia:
    """
    Make a changed copy of an image.

    :param client: The Provider's client.
    :param settings: The manifest's ``spec.config.media.images``.
    :param image: The image to change.
    :param prompt: What to change, as the LLM wrote it.
    :returns: The new image.
    :raises openai.OpenAIError: If the Provider refuses or fails the request.
    :raises MediaCallError: If its answer has no image.
    """
    filename = f"image.{image.extension}"
    # the SDK uploads a file given as a tuple of its name, its bytes and its content type.
    upload = (filename, image.content, image.content_type)
    response = client.images.edit(
        model=settings.model,
        image=upload,
        prompt=prompt,
        size=settings.size,  # type: ignore[arg-type]
        quality=settings.quality,
        output_format=IMAGE_EXTENSION,
        n=1,
    )
    made = image_of(response)
    return made


def speak(client: openai.OpenAI, settings: SAMLLMClientSpecConfigMediaSpeech, text: str) -> MadeMedia:
    """
    Make a recording of a text, read aloud.

    :param client: The Provider's client.
    :param settings: The manifest's ``spec.config.media.speech``.
    :param text: The text that the LLM wrote.
    :returns: The recording, as MP3.
    :raises openai.OpenAIError: If the Provider refuses or fails the request.
    :raises MediaCallError: If its answer has no recording.
    """
    messages: list[ChatCompletionMessageParam] = [system_message(SPEECH_INSTRUCTIONS), user_message(text)]
    audio_settings = ChatCompletionAudioParam(voice=settings.voice, format=SPEECH_EXTENSION)
    response = client.chat.completions.create(
        model=settings.model,
        modalities=SPEECH_MODALITIES,
        audio=audio_settings,
        messages=messages,
    )
    if not response.choices:
        raise MediaCallError("the provider returned no recording.")
    audio = response.choices[0].message.audio
    if audio is None or not audio.data:
        raise MediaCallError("the provider returned no recording.")
    content = base64.b64decode(audio.data)
    made = MadeMedia(content=content, content_type=SPEECH_CONTENT_TYPE, extension=SPEECH_EXTENSION)
    usage = response.usage
    if usage is not None:
        made.prompt_tokens = usage.prompt_tokens
        made.completion_tokens = usage.completion_tokens
        made.total_tokens = usage.total_tokens
    return made


def transcribe(
    client: openai.OpenAI,
    settings: SAMLLMClientSpecConfigMediaTranscription,
    content: bytes,
    extension: str,
) -> Transcript:
    """
    Write down what a recording says.

    A model reports its usage in tokens, e.g. ``gpt-4o-transcribe``, or in seconds of audio, e.g. ``gpt-transcribe``.

    :param client: The Provider's client.
    :param settings: The manifest's ``spec.config.media.transcription``.
    :param content: The recording.
    :param extension: Its format, e.g. ``webm``, which the Provider reads from the file's name.
    :returns: The text, and its usage.
    :raises openai.OpenAIError: If the Provider refuses or fails the request.
    """
    # the SDK uploads a file given as a tuple of its name and its bytes.
    upload = (f"recording.{extension}", content)
    response = client.audio.transcriptions.create(model=settings.model, file=upload)
    transcript = Transcript(text=response.text.strip())
    usage = response.usage
    if usage is None:
        return transcript
    if usage.type == "tokens":
        transcript.prompt_tokens = usage.input_tokens
        transcript.completion_tokens = usage.output_tokens
        transcript.total_tokens = usage.total_tokens
    else:
        transcript.seconds = usage.seconds
    return transcript


__all__ = [
    "IMAGE_CONTENT_TYPE",
    "IMAGE_EXTENSION",
    "SPEECH_CONTENT_TYPE",
    "SPEECH_EXTENSION",
    "SPEECH_INSTRUCTIONS",
    "SPEECH_MODALITIES",
    "MadeMedia",
    "MediaCallError",
    "SourceImage",
    "Transcript",
    "create_image",
    "edit_image",
    "image_of",
    "speak",
    "transcribe",
]
