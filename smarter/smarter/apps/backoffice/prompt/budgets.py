"""
The resources whose budgets a prompt to an LLMClient must respect, in the order in which they are checked.

A prompt is charged to the Provider that answers it, the LLMClient, the user who pays for it and that user's account,
and the Smarter API key that authenticated it, if one did. :func:`prompt_budget_resources` lists those that there
are, in one place, so that its two readers never disagree:

- :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.lifecycle.begin.BeginPromptMixin.authorize_budgets`
  checks each one's budgets before the harness calls the LLM, through core's charge authorization;
- the web console's budgets diagram (:mod:`smarter.apps.backoffice.dashboard.diagrams.budget_checks`) draws them.

It belongs to the prompt app because it says what a prompt is charged to; enforcing a budget is core's.
"""

from typing import Optional

from smarter.apps.core.account.models import UserProfile
from smarter.lib.django.models import TimestampedModel


def prompt_budget_resources(
    provider: Optional[TimestampedModel],
    llmclient: Optional[TimestampedModel],
    billed_user_profile: Optional[UserProfile],
    smarter_api_key: Optional[TimestampedModel] = None,
) -> list[TimestampedModel]:
    """
    Return everything that a prompt to an LLMClient is charged to, in the order in which their budgets are checked.

    :param provider: The Provider that answers it, if it is known.
    :param llmclient: The LLMClient.
    :param billed_user_profile: Who pays for it: the LLMClient's owner, or in the web console's workbench, the person
        who is prompting.
    :param smarter_api_key: The Smarter API key that authenticated it, if one did.
    :returns: Those of them that there are, with the account of the user who pays after the user.
    """
    account = getattr(billed_user_profile, "account", None)
    candidates = [provider, llmclient, billed_user_profile, account, smarter_api_key]
    return [candidate for candidate in candidates if candidate is not None]


__all__ = ["prompt_budget_resources"]
