"""
The resources whose budgets a prompt to an LLMClient must respect, in the order in which they are checked.

A prompt is charged to the Provider that answers it, the LLMClient, the user who pays for it and that user's account,
and the Smarter API key that authenticated it, if one did. :func:`prompt_budget_resources` lists those that there
are, in one place, so that its two readers never disagree:

- :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.lifecycle.begin.BeginPromptMixin.authorize_budgets`
  checks each one's budgets before the harness calls the LLM, through core's charge authorization;
- the web console's budgets diagram (:mod:`smarter.apps.backoffice.dashboard.diagrams.budget_checks`) draws them.

It belongs to the prompt app because it says what a prompt is charged to; enforcing a budget is core's.

The package's modules:

- :mod:`~smarter.apps.backoffice.prompt.budgets.resources`: :func:`prompt_budget_resources`.
"""

from .resources import (
    prompt_budget_resources,
)

__all__ = [
    "prompt_budget_resources",
]
