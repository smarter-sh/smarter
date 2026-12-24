"""
The context windows of a Provider's models: the most tokens that one request and its answer may hold together.

A model's window is :attr:`~smarter.apps.backoffice.provider.models.ProviderModel.context_window`. It comes from two
places:

- ``initialize_providers`` reads it from the vendor's model listing, when the vendor reports it, e.g. Anthropic's
  ``max_input_tokens`` or Gemini's ``inputTokenLimit``;
- the harness learns it when the model rejects a request as longer than its window, and the rejection names the
  window, e.g. OpenAI's "maximum context length is 128000 tokens". :func:`save_context_window` keeps it, in the
  worker (:func:`~smarter.apps.backoffice.provider.tasks.context_windows.save_learned_context_window`).

The harness reads it with :func:`cached_context_window` before each prompt, to know when to compact a conversation.
See :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`.
"""

from typing import Optional

from cache_results import cache_results

from smarter.lib import logging

from .models import ProviderModel

logger = logging.getSmarterLogger(__name__)

CONTEXT_WINDOW_CACHE_TIMEOUT = 3600
"""Seconds that a model's window is cached: one hour.

A learned window invalidates it at once.
"""


@cache_results(timeout=CONTEXT_WINDOW_CACHE_TIMEOUT)
def cached_context_window(provider_id: int, model: str) -> Optional[int]:
    """
    Return a model's context window, as its ProviderModel row knows it.

    :param provider_id: The Provider's id.
    :param model: The model's name, e.g. ``gpt-5``.
    :returns: The window, in tokens, or None when the row doesn't know it, or there is no row.
    """
    rows = ProviderModel.objects.filter(provider_id=provider_id, name=model)
    window: Optional[int] = rows.values_list("context_window", flat=True).first()
    return window


def save_context_window(provider_id: int, model: str, context_window: int) -> bool:
    """
    Keep a context window that a model's rejection named, when its row knows none, or a larger one.

    A rejection is the model's own word, so it replaces a larger window from the listing: an organization's limit,
    or a deployment's, may be smaller than the vendor's.

    :param provider_id: The Provider's id.
    :param model: The model's name.
    :param context_window: The window that the rejection named, in tokens.
    :returns: True if a row was changed.
    """
    provider_model = ProviderModel.objects.filter(provider_id=provider_id, name=model).first()
    if provider_model is None:
        logger.debug("provider %s lists no model %s, whose window is %s", provider_id, model, context_window)
        return False
    known = provider_model.context_window
    if known is not None and known <= context_window:
        return False
    provider_model.context_window = context_window
    provider_model.save(update_fields=["context_window", "updated_at"])
    cached_context_window.invalidate(provider_id, model)
    logger.info("model %s of provider %s has a context window of %s tokens", model, provider_id, context_window)
    return True


__all__ = ["CONTEXT_WINDOW_CACHE_TIMEOUT", "cached_context_window", "save_context_window"]
