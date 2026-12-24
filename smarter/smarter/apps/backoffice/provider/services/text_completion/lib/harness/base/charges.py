"""
The charges for the tokens that a prompt uses: who and what pays for each response of the LLM.

Every response of the LLM uses tokens, which the provider bills. Smarter records a charge for them against each
resource that the prompt used, so that budgets can limit each one and the usage reports can show where the tokens
went. One response is charged to:

- the resources that answered it, e.g. the Provider and the LLMClient, or a plugin or tool;
- for a model call's own completion, also the person who is billed (the LLMClient's owner, or in the web console's
  workbench, the person who is prompting), their account, and the Smarter API key that authenticated the prompt.

A tool's charge, whose tokens are the completion's, goes to the tool's resources only, so that a model call's tokens
are counted once for the person and the account.

Each charge is a database write, so :meth:`ProviderCharges._create_charge_by_type` queues it for the Celery worker
(``queue_create_charge``), and the prompt never waits for it.
"""

from typing import Optional

from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.provider.pricing import priced_provider_name
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tasks.queue import queue_create_charge
from smarter.common.exceptions import SmarterValueError

from .state import (
    ProviderState,
)


class ProviderCharges(ProviderState):
    """Charges the resources of a prompt, and its user, for the tokens of a response."""

    def _create_charge_by_type(
        self,
        resource_locators: list[str],
        charge_type: str,
        charge_user: bool = True,
        *,
        usage: Optional[CompletionUsage] = None,
        model: Optional[str] = None,
    ) -> None:
        """
        Charge each resource for the tokens of the last response: one charge per resource, queued for the worker.

        :param resource_locators: The record locators of the resources to charge, e.g. the Provider and the LLMClient.
        :param charge_type: The type of charge (e.g., prompt completion, tool, plugin).
        :param charge_user: Whether to charge the user, their account and the Smarter API key too, which every model
            call's completion charge does. The user is :attr:`billed_user_profile`: the LLMClient's owner, or in the
            web console's workbench, the person who is prompting. A plugin's or a tool's charge, whose tokens are the
            completion's, goes to the tool's own resources only, so that a model call's tokens are counted once for
            the user and the account.
        :param usage: The tokens to charge, for a model call that isn't the last response, e.g. the summary of a
            compaction. None for the last response's: :attr:`prompt_tokens`, :attr:`completion_tokens` and
            :attr:`total_tokens`.
        :param model: The model that answered the call, which prices its tokens. None for the prompt's.
        :raises SmarterValueError: If there are no resources, no tokens, no prompt, or nobody to bill.
        """
        if not resource_locators:
            raise SmarterValueError(f"{self.formatted_class_name}: resource_locators must be provided")
        prompt_tokens = self.prompt_tokens
        completion_tokens = self.completion_tokens
        total_tokens = self.total_tokens
        if usage is not None:
            prompt_tokens = usage.prompt_tokens
            completion_tokens = usage.completion_tokens
            total_tokens = usage.total_tokens
        if completion_tokens is None or prompt_tokens is None or total_tokens is None:
            raise SmarterValueError(
                f"{self.formatted_class_name}: completion_tokens, prompt_tokens, and total_tokens must be set before creating a charge."
            )
        billed_user_profile = self.billed_user_profile
        if not isinstance(billed_user_profile, UserProfile):
            raise SmarterValueError("Account is required to create a charge record.")
        if not self.prompt:
            raise SmarterValueError("Prompt is required to create a charge record.")

        charged = list(resource_locators)
        if charge_user:
            charged.append(billed_user_profile.record_locator)
            charged.append(billed_user_profile.account.record_locator)
            if self.smarter_api_key is not None:
                charged.append(self.smarter_api_key.record_locator)

        priced_as = priced_provider_name(self.provider)
        charged_model = model or self.model
        for resource_locator in charged:
            queue_create_charge(
                resource_locator,
                charge_type,
                prompt_tokens,
                completion_tokens,
                total_tokens,
                provider=self.provider_name,
                model=charged_model,
                priced_as=priced_as,
            )


__all__ = ["ProviderCharges"]
