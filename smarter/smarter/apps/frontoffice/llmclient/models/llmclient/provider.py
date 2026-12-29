"""The part of the LLMClient model that selects the LLM, and the default settings of its prompts."""

from django.core.exceptions import ValidationError
from django.db import models

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.common.conf import smarter_settings
from smarter.common.helpers.llm import get_date_time_string
from smarter.lib.openai.enum import OPENAI_REASONING_EFFORTS


def validate_provider(value):
    """
    Validate that a name is that of an active Provider.

    It is the validator of :attr:`LLMClientProvider.provider`.

    :param value: The Provider's name, in lower case.
    :raises ~django.core.exceptions.ValidationError: If there is no active Provider of that name.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.harness.providers import (
        smarter_compatible_client,
    )

    provider_names = [name.lower() for name in smarter_compatible_client.all]
    if value not in provider_names:
        raise ValidationError(
            "%(value)s is not a valid provider. Valid providers are: %(providers)s",
            params={"value": value, "providers": str(provider_names)},
        )


class LLMClientProvider(MetaDataWithOwnershipModel):
    """The LLMClient's Provider and model, its system role, and the default settings of its prompts."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    #: The name of the Provider whose API runs the prompts.
    #: Example: "openai"
    provider = models.CharField(
        default=smarter_settings.llm_default_provider,
        max_length=255,
        blank=True,
        null=True,
        validators=[validate_provider],
    )

    #: The model that answers prompts.
    #: Example: "gpt-6-luna"
    default_model = models.CharField(max_length=255, blank=True, null=True)

    #: The system role: the instructions that precede every conversation.
    #: Example: "You are a helpful assistant."
    default_system_role = models.TextField(default=smarter_settings.llm_default_system_role, blank=True, null=True)

    #: The sampling temperature of the model. A higher value makes the answers more varied.
    #: Example: 0.7
    default_temperature = models.FloatField(default=smarter_settings.llm_default_temperature, blank=True, null=True)

    #: The amount of reasoning of a reasoning model before it answers: the ``reasoning_effort`` of the chat completions
    #: API. None selects the model's own default.
    #: Example: "high"
    default_reasoning_effort = models.CharField(
        max_length=16,
        choices=[(effort, effort) for effort in OPENAI_REASONING_EFFORTS],
        blank=True,
        null=True,
    )

    #: The maximum number of tokens in an answer.
    #: Example: 1024
    default_max_tokens = models.IntegerField(default=smarter_settings.llm_default_max_tokens, blank=True, null=True)

    @property
    def default_system_role_enhanced(self) -> str:
        """
        The system role, preceded by a sentence with the current date and time.

        LLMs don't know the current date. See :func:`~smarter.common.helpers.llm.get_date_time_string`.

        :returns: The text, e.g. ``The current date/time is Monday, 2026-01-05T09:30:00-0800``, followed on the next
            line by ``You are a helpful assistant.``
        """
        return f"{get_date_time_string()}{self.default_system_role}"


__all__ = ["LLMClientProvider", "validate_provider"]
