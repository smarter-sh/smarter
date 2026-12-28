"""
Check that the harness has everything a prompt needs, before it sends anything.

:meth:`ProviderValidation.validate` raises :class:`~smarter.common.exceptions.SmarterValueError` when the prompt,
its Provider's settings or the Provider's API key are missing, or when the default model is not one that the Provider
offers. A missing API key is logged with instructions for setting one. :meth:`ProviderValidation.ready` also checks
that the person who is billed may be charged for the prompt, before its first request.
"""

from functools import cached_property

from smarter.apps.backoffice.provider.const import BUILTIN_PROVIDER_API_KEY_SECRET_NAMES
from smarter.apps.core.account.models import charge_authorization
from smarter.common.conf.env import is_missing_value
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib import logging

from .prompt_run import (
    should_log,
)
from .settings import (
    ProviderSettings,
)

logger = logging.getSmarterLogger(__name__, condition_func=should_log)

REQUIRED_ATTRIBUTES = {
    "data": "data object",
    "user": "user object",
    "default_model": "default_model",
    "default_system_role": "default_system_role",
    "default_temperature": "default_temperature",
    "default_max_tokens": "default_max_tokens",
}
"""The attributes, besides the prompt, that a provider can't run a prompt without, in the order that they are checked, and their names in errors."""


class ProviderValidation(ProviderSettings):
    """
    Checks that the harness has everything that a prompt needs, and that its user may be charged.

    :meth:`validate` raises an exception that says what is missing, and :attr:`ready` returns whether the harness can
    run.
    """

    def validate(self):
        """
        Check that the prompt, its request, its user and the Provider's settings are all set.

        If the harness has no account, it is given the account of the prompt's owner.

        :raises SmarterValueError: If something is missing, or the default model isn't one that the Provider offers.
        :raises SmarterConfigurationError: If the Provider has no API key.
        """
        if not self.prompt:
            raise SmarterValueError(f"{self.formatted_class_name}: prompt object is required")
        for attribute, description in REQUIRED_ATTRIBUTES.items():
            if not getattr(self, attribute):
                raise SmarterValueError(f"{self.formatted_class_name}: {description} is required")
        if is_missing_value(self.api_key):
            self.raise_missing_api_key()

        if self.valid_chat_completion_models and self.default_model not in self.valid_chat_completion_models:
            raise SmarterValueError(
                f"Internal error. Invalid default model: {self.default_model} not found in list of valid {self.provider_name} models {self.valid_chat_completion_models}."
            )

        if not self.account:
            self.account = self.prompt.user_profile.account

    def raise_missing_api_key(self):
        """
        Log how to set the Provider's missing API key, and raise.

        A built-in Provider is created without a key when its Secret doesn't exist, so that the platform runs without
        it. Its prompts fail here, with an error that the prompt's response reports, rather than in the provider's SDK.
        The key's only source is the Provider's API key Secret, which no service reads from the environment (ADR-038,
        phase 3): the error says how to set the Secret.

        :raises SmarterConfigurationError: Always.
        """
        secret_name = BUILTIN_PROVIDER_API_KEY_SECRET_NAMES.get(str(self.provider_name))
        if secret_name is None:
            # not a built-in Provider: its key is the Secret that its manifest names, not a bootstrap secret.
            message = (
                f"The {self.provider_name} Provider has no API key. Set the API key Secret that its manifest "
                "names, in the web console or with smarter apply."
            )
            logger.error(
                SmarterFormattedText.banner(
                    f"[PROVIDER WITHOUT API KEY] Prompts to the {self.provider_name} Provider fail: it has no API key.",
                    "Set the API key Secret that its manifest names, in the web console or with smarter apply.",
                )
            )
            raise SmarterConfigurationError(message)
        message = (
            f"The {self.provider_name} Provider has no API key. Set its API key Secret, {secret_name}, in the web "
            "console or with smarter apply. On a new platform, the init Job creates it from the platform's "
            "bootstrap secrets."
        )
        logger.error(
            SmarterFormattedText.banner(
                f"[PROVIDER WITHOUT API KEY] Prompts to the {self.provider_name} Provider fail: it has no API key.",
                f"Set its API key Secret, {secret_name}, in the web console or with smarter apply.",
                "",
                "On a new platform, the init Job creates it from the platform's bootstrap secrets: the Helm",
                f"chart's bootstrapSecrets, or, locally, bootstrap-secrets/{secret_name} (make bootstrap-secrets).",
            )
        )
        raise SmarterConfigurationError(message)

    @cached_property
    def ready(self) -> bool:
        """
        Return whether the harness is ready to run a prompt: it has a prompt, a request and an account.

        :returns: True if it is ready.
        :raises SmarterBudgetExceededError: If a budget forbids charges to the user who pays.
        """
        retval = bool(self.prompt) and bool(self.data) and bool(self.account)
        if retval:
            charge_authorization(self.billed_user_profile.record_locator, self.__class__.__name__)  # type: ignore
        return retval


__all__ = ["ProviderValidation"]
