"""
The steps of a prompt's lifecycle, which :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.SmarterHarness.harness` runs in order.

Each step is a mixin of its own, and each builds on the one before it, so that a step can call the steps that come
before it:

1. :mod:`.begin`: reset the harness for the prompt, check its budgets, and send ``prompt_started``.
2. :mod:`.prepare`: read the settings, build the thread, run the input guardrails, and choose the tools.
3. :mod:`.local_answers`: the answers that Smarter writes itself, without the LLM, and the final response.
4. :mod:`.llm_requests`: send the first request, then answer the LLM's tool calls round by round.
5. :mod:`.failures`: answer a prompt that failed, with the provider's error or Smarter's.
6. :mod:`.finish`: save what the prompt changed, send ``prompt_finished``, and return the response.

The first step builds on the rules that every step uses, in :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base`: tools, tool calls, confirmations,
guardrails, caching, the Interview, side by side, model quirks and charges. :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.SmarterHarness` builds
on the last step, :class:`.finish.FinishPromptMixin`.
"""

from .finish import FinishPromptMixin

__all__ = ["FinishPromptMixin"]
