"""
The resources whose budgets a prompt must respect.

:meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.client.OpenAICompatibleHarness.authorize_budgets`
checks them before it calls the LLM, and the web console's budgets diagram
(:mod:`smarter.apps.backoffice.dashboard.diagrams.budget_checks`) draws them, so that the two never disagree.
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
