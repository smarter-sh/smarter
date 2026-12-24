"""The LLM that an LLMClient sends its prompts to, and the settings of each prompt."""

from django.core.exceptions import ValidationError
from django.db import models

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.common.conf import smarter_settings
from smarter.common.helpers.llm import get_date_time_string
from smarter.lib.openai.enum import OPENAI_REASONING_EFFORTS


def validate_provider(value):
    """
    Validate that the provider is in the list of valid prompt providers.

    :param value: The provider value to validate.
    :raises ValidationError: If the provider is not valid.

    :returns: None
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.provider.services.text_completion.providers import (
        smarter_compatible_client,
    )

    provider_names = [name.lower() for name in smarter_compatible_client.all]
    if value not in provider_names:
        raise ValidationError(
            "%(value)s is not a valid provider. Valid providers are: %(providers)s",
            params={"value": value, "providers": str(provider_names)},
        )


class LLMClientProvider(MetaDataWithOwnershipModel):
    """The LLMClient's provider and model, its system role, and the defaults of its prompts."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    #: The Smarter Provider for the LLMClient's language model.
    #: Example: "openai"
    provider = models.CharField(
        default=smarter_settings.llm_default_provider,
        max_length=255,
        blank=True,
        null=True,
        validators=[validate_provider],
    )

    #: The default language model used by the LLMClient.
    #: Example: "gpt-6-luna"
    default_model = models.CharField(max_length=255, blank=True, null=True)

    #: The default system role prompt for the LLMClient.
    #: Example: "You are a helpful assistant."
    default_system_role = models.TextField(default=smarter_settings.llm_default_system_role, blank=True, null=True)

    #: The default temperature setting for the LLMClient's language model.
    #: Example: 0.7
    default_temperature = models.FloatField(default=smarter_settings.llm_default_temperature, blank=True, null=True)

    #: How much a reasoning model reasons before it answers, the chat completions api's
    #: ``reasoning_effort``. None leaves it to the model's own default.
    #: Example: "high"
    default_reasoning_effort = models.CharField(
        max_length=16,
        choices=[(effort, effort) for effort in OPENAI_REASONING_EFFORTS],
        blank=True,
        null=True,
    )

    #: The default maximum tokens for the LLMClient's language model responses.
    #: Example: 1024
    default_max_tokens = models.IntegerField(default=smarter_settings.llm_default_max_tokens, blank=True, null=True)

    @property
    def default_system_role_enhanced(self) -> str:
        """
        Prepends a date/time string to the default_system_role.

        Example: "2024-06-01 12:00:00 System: You are a helpful assistant."
        :returns: enhanced system role string
        :rtype: str
        """
        return f"{get_date_time_string()}{self.default_system_role}"


__all__ = ["LLMClientProvider", "validate_provider"]
