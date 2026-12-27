"""
The checks of a Provider's model, and their results.

- :class:`ProviderModelVerificationTypes` lists the capabilities that are checked, e.g. tools or streaming.
- :class:`ProviderModelVerification` is the result of one check of one model.

The functions that run the checks are in :mod:`smarter.apps.backoffice.provider.verification.provider_model`.
"""

import datetime
from typing import Optional

from django.db import models

from smarter.apps.backoffice.provider.const import (
    VERIFICATION_LEAD_TIME,
    VERIFICATION_LIFETIME,
)
from smarter.lib.django.models import TimestampedModel

from .provider_model import ProviderModel


class ProviderModelVerificationTypes(models.TextChoices):
    """
    The capabilities of a Provider's model that its verification checks.

    Each is one function of :mod:`smarter.apps.backoffice.provider.verification.provider_model`, which runs only if the
    model claims the capability with the matching ``supports_*`` field, and its result is one
    :class:`ProviderModelVerification` row.
    """

    STREAMING = "streaming", "Streaming"
    """The model streams its answer (``supports_streaming``)."""

    TOOLS = "tools", "Tools"
    """The model accepts a request that offers it a tool (``supports_tools``)."""

    TEXT_INPUT = "text_input", "Text Input"
    """The model accepts a text prompt (``supports_text_input``)."""

    IMAGE_INPUT = "image_input", "Image Input"
    """The model accepts a prompt that contains an image (``supports_image_input``)."""

    AUDIO_INPUT = "audio_input", "Audio Input"
    """The Provider transcribes an audio file (``supports_audio_input``)."""

    FINE_TUNING = "fine_tuning", "Fine Tuning"
    """The Provider accepts a fine-tuning job of the model (``supports_fine_tuning``)."""

    SEARCH = "search", "Search"
    """The Provider's search endpoint, which OpenAI has withdrawn, so this check always fails (``supports_search``)."""

    CODE_INTERPRETER = "code_interpreter", "Code Interpreter"
    """The model is one of those known to have a code interpreter (``supports_code_interpreter``)."""

    TEXT_TO_IMAGE = "text_to_image", "Text to Image"
    """The model generates an image from a text prompt (``supports_image_generation``)."""

    TEXT_TO_AUDIO = "text_to_audio", "Text to Audio"
    """The model generates speech from text (``supports_audio_generation``)."""

    TEXT_TO_TEXT = "text_to_text", "Text to Text"
    """The model answers a text prompt with text (``supports_text_generation``)."""

    TRANSLATION = "translation", "Translation"
    """The model translates a word into Spanish (``supports_translation``)."""

    SUMMARIZATION = "summarization", "Summarization"
    """The model summarizes a paragraph in ten words or fewer (``supports_summarization``)."""


class ProviderModelVerification(TimestampedModel):
    """
    One capability check of a Provider's model, of one :class:`ProviderModelVerificationTypes`, and its result.

    E.g. that the model accepts tools, or streams its answers. A failed check keeps its error message.
    """

    class Meta:
        verbose_name = "Provider Model Verification"
        verbose_name_plural = "Provider Model Verifications"
        constraints = [
            models.UniqueConstraint(
                fields=["provider_model", "verification_type"], name="provider_providermodelverification_unique"
            ),
        ]

    provider_model = models.ForeignKey(ProviderModel, on_delete=models.CASCADE, blank=False, null=False)
    verification_type = models.CharField(
        max_length=32,
        choices=ProviderModelVerificationTypes,
        default=ProviderModelVerificationTypes.TEXT_INPUT,
        blank=False,
        null=False,
    )
    is_successful = models.BooleanField(default=False, blank=False, null=False)
    error_message = models.TextField(blank=True, null=True)

    @property
    def is_valid(self) -> bool:
        """
        Return whether the check succeeded less than ``VERIFICATION_LIFETIME`` seconds ago.

        A check with a valid result need not run again. A verification saved within the last second has an
        ``elapsed_updated`` of 0, which is valid.

        :returns: True if the result still holds. A failed check, or a row that has not been saved, is never valid.
        """
        if self.elapsed_updated is None:
            return False
        return self.is_successful and self.elapsed_updated < VERIFICATION_LIFETIME

    @property
    def next_verification(self) -> Optional[datetime.datetime]:
        """
        Return when the check is due again: ``VERIFICATION_LEAD_TIME`` seconds before its result expires.

        :returns: The time, or None for a verification that has not been saved yet.
        """
        if self.updated_at is None:
            return None
        return self.updated_at + datetime.timedelta(seconds=VERIFICATION_LIFETIME - VERIFICATION_LEAD_TIME)

    def __str__(self) -> str:
        """String representation of the verification."""
        return f"{self.provider_model.name} - {self.verification_type}: {'Success' if self.is_successful else 'Failed'}"


__all__ = ["ProviderModelVerification", "ProviderModelVerificationTypes"]
