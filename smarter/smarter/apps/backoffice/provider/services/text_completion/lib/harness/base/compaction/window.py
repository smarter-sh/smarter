"""
How many tokens one request of a prompt may send: its model's context window, and the LLMClient's budget.

A model's context window is the most tokens that a request and its answer may hold together. The harness knows it
from, in order:

1. a rejection: a model that rejected a request as too long, with a message that names its window, e.g. "maximum
   context length is 128000 tokens", is remembered in this process at once (:data:`LEARNED_CONTEXT_WINDOWS`), and on
   its ProviderModel row by the worker, for every other process;
2. the model's ProviderModel row, which ``initialize_providers`` fills from the vendor's model listing, when the
   vendor reports it;
3. ``SMARTER_LLM_DEFAULT_CONTEXT_WINDOW``.

A request may send the window less the tokens of its answer (``max_completion_tokens``), and no more than the
LLMClient's budget: its manifest's ``spec.config.compaction.maxContextTokens``, or the platform's
``SMARTER_LLM_MAX_CONTEXT_TOKENS``. The budget keeps each prompt of a long chat from costing more and more, long
before the window is reached. :func:`request_token_limit` gives the smaller of the two.
"""

from typing import Optional

from smarter.apps.backoffice.provider.context_windows import cached_context_window
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

MINIMUM_REQUEST_TOKENS = 1_000
"""The fewest tokens that a request may send, whatever its window and answer: a system prompt and one message."""

LEARNED_CONTEXT_WINDOWS: dict[tuple[str, str], int] = {}
"""The context windows that models' rejections named in this process, by the Provider's name and the model's.

The worker keeps them on the models' rows too, for the other processes; until it has, this process knows them.
"""


def learned_context_window(provider_name: Optional[str], model: str) -> Optional[int]:
    """
    Return the context window that a model's rejection named in this process, if one did.

    :param provider_name: The Provider's name.
    :param model: The model's name.
    :returns: The window, in tokens, or None.
    """
    key = (provider_name or "", model)
    window = LEARNED_CONTEXT_WINDOWS.get(key)
    return window


def learn_context_window(provider_id: Optional[int], provider_name: Optional[str], model: str, window: int) -> None:
    """
    Remember the context window that a model's rejection named: in this process, and on the model's row.

    :param provider_id: The Provider's id, or None for a harness without a Provider row, whose window this process
        remembers alone.
    :param provider_name: The Provider's name.
    :param model: The model's name.
    :param window: The window, in tokens.
    """
    key = (provider_name or "", model)
    known = LEARNED_CONTEXT_WINDOWS.get(key)
    if known is not None and known <= window:
        return
    LEARNED_CONTEXT_WINDOWS[key] = window
    logger.info("model %s of provider %s has a context window of %s tokens", model, provider_name, window)
    if provider_id is None:
        return
    # imported here: the queue module imports the provider app's tasks, which load Celery.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.provider.tasks.queue import (
        queue_save_learned_context_window,
    )

    queue_save_learned_context_window(provider_id, model, window)


def context_window(provider_id: Optional[int], provider_name: Optional[str], model: str) -> int:
    """
    Return a model's context window: learned, listed, or the platform's default.

    :param provider_id: The Provider's id, or None for a harness without a Provider row.
    :param provider_name: The Provider's name.
    :param model: The model's name.
    :returns: The window, in tokens.
    """
    learned = learned_context_window(provider_name, model)
    if learned is not None:
        return learned
    if provider_id is not None:
        listed = cached_context_window(provider_id, model)
        if listed is not None:
            return listed
    default = smarter_settings.llm_default_context_window
    return default


def request_token_limit(window: int, max_completion_tokens: Optional[int], budget: int) -> int:
    """
    Return the most tokens that a request may send: the window less its answer's tokens, and at most the budget.

    :param window: The model's context window, in tokens.
    :param max_completion_tokens: The most tokens of the request's answer, or None for the model's own default,
        which is then taken as nothing.
    :param budget: The LLMClient's budget, in tokens.
    :returns: The limit, at least :data:`MINIMUM_REQUEST_TOKENS`.
    """
    answer_tokens = max_completion_tokens or 0
    room = window - answer_tokens
    limit = min(room, budget)
    limit = max(limit, MINIMUM_REQUEST_TOKENS)
    return limit


__all__ = [
    "LEARNED_CONTEXT_WINDOWS",
    "MINIMUM_REQUEST_TOKENS",
    "context_window",
    "learn_context_window",
    "learned_context_window",
    "request_token_limit",
]
