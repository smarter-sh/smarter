"""
A transcription of what a person said into Smarter Chat's microphone.

An LLMClient whose manifest has ``spec.config.media.transcription`` shows a microphone in the chat. The chat records the
person, and posts the recording to the transcription api
(:class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptTranscriptionView`), which turns it into text here. The
chat puts the text in the message box, where the person reads it, changes it, and sends it as any other message.

The recording is saved nowhere but the journal of the request, as a prompt's text is. The call is journaled, and charged
as ``media`` to the LLMClient, its Provider, its owner and the owner's account, once their budgets allow it.
Transcriptions don't count toward ``spec.config.media.maxPerConversation``, which caps the files that the LLM makes.

The recording and its text are a person's content, so nothing here logs them.
"""

import base64
import binascii
from typing import Optional

import openai

from smarter.apps.core.account.models import UserProfile, charge_authorization
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .calls import Transcript, transcribe
from .charges import MediaPayer, MediaUsage, charge_media
from .providers import media_client, media_provider, speaks_openai

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

TRANSCRIPTION_KIND = "transcription"
"""What the journal and the charges call a transcription."""

MAX_RECORDING_BYTES = 1_500_000
"""
The size of the largest recording that is accepted, in bytes.

It is about three minutes of speech, as a browser records it. Once base64-encoded, it still fits Django's limit on a
request body.
"""


class TranscriptionError(Exception):
    """
    A recording that can't be transcribed.

    :param message: What went wrong, for the person: it never holds the recording, or a secret.
    :param status: The http status of the error: 400 for a bad recording, 403 for an LLMClient without a microphone,
        or 502 for a Provider that failed.
    """

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def recording_of(data: str) -> bytes:
    """
    Decode a base64-encoded recording.

    :param data: The recording, base64-encoded.
    :returns: The recording.
    :raises TranscriptionError: If it isn't base64, or is empty or too long.
    """
    try:
        recording = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as e:
        raise TranscriptionError("The recording is not base64-encoded.", 400) from e
    if not recording:
        raise TranscriptionError("The recording is empty.", 400)
    if len(recording) > MAX_RECORDING_BYTES:
        raise TranscriptionError("The recording is too long.", 400)
    return recording


def payer_of(llmclient: LLMClient) -> MediaPayer:
    """
    Return who pays for an LLMClient's transcriptions: the LLMClient, and its owner and their account.

    :param llmclient: The LLMClient.
    :returns: Who pays.
    """
    charged = [llmclient.record_locator]
    user_id = None
    owner: Optional[UserProfile] = llmclient.user_profile
    if owner is not None:
        charged.append(owner.record_locator)
        charged.append(owner.account.record_locator)
        user_id = owner.user.pk
    return MediaPayer(llmclient.record_locator, charged, user_id)


def transcribe_recording(llmclient: LLMClient, recording: bytes, extension: str) -> Transcript:
    """
    Transcribe a person's recording, and charge it.

    The recording comes from the microphone, or is attached. The LLMClient's manifest names the Provider and the model.

    :param llmclient: The LLMClient whose chat recorded it.
    :param recording: The recording.
    :param extension: Its format, e.g. ``webm``.
    :returns: The text.
    :raises TranscriptionError: If the LLMClient has no microphone, or its Provider can't, or didn't, transcribe it.
    :raises SmarterBudgetExceededError: If a budget of the LLMClient, its owner or their account is used up.
    """
    settings = llmclient.media_settings()
    if settings is None or settings.transcription is None:
        raise TranscriptionError("This LLMClient has no microphone.", 403)
    transcription = settings.transcription
    payer = payer_of(llmclient)
    charge_authorization(payer.charged_locators, transcribe_recording.__name__)
    name = transcription.provider or llmclient.provider
    owner = None
    if llmclient.user_profile is not None:
        owner = llmclient.user_profile.user
    provider = media_provider(name, owner)
    if provider is None or not speaks_openai(provider):
        logger.warning("llmclient %s: transcription provider %s is not available", llmclient.record_locator, name)
        raise TranscriptionError("The LLMClient can't transcribe recordings right now.", 502)
    try:
        transcript = transcribe(media_client(provider), transcription, recording, extension)
    except openai.OpenAIError as e:
        logger.warning("llmclient %s: provider %s transcribed nothing: %s", llmclient.record_locator, name, type(e))
        raise TranscriptionError("The recording could not be transcribed. Try again.", 502) from e
    usage = MediaUsage(transcript.prompt_tokens, transcript.completion_tokens, transcript.total_tokens)
    usage.seconds = transcript.seconds
    charge_media(
        transcribe_recording,
        payer,
        kind=TRANSCRIPTION_KIND,
        provider_name=provider.name,
        provider_locator=provider.record_locator,
        model=transcription.model,
        usage=usage,
    )
    logger.info("llmclient %s: transcribed a recording of %s bytes", llmclient.record_locator, len(recording))
    return transcript


__all__ = [
    "MAX_RECORDING_BYTES",
    "TRANSCRIPTION_KIND",
    "TranscriptionError",
    "payer_of",
    "recording_of",
    "transcribe_recording",
]
