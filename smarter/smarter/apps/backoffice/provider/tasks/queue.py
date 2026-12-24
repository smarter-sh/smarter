"""
The one place that queues the provider app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker. Each function queues
its task once the current transaction commits, so that the worker finds the row it verifies.
"""

from django.db import transaction

from smarter.apps.backoffice.provider.models import Provider, ProviderModel

from .context_windows import save_learned_context_window
from .verify import verify_provider, verify_provider_model


def queue_verify_provider(provider: Provider) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.provider.tasks.verify.verify_provider`, which runs a provider's test bank.

    The ``provider_verification_requested`` receiver calls it, e.g. when :meth:`Provider.verify` is called.

    :param provider: The Provider.
    """
    provider_id = provider.pk
    transaction.on_commit(lambda: verify_provider.delay(provider_id=provider_id))


def queue_verify_provider_model(provider_model: ProviderModel) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.provider.tasks.verify.verify_provider_model`, which runs a provider model's test bank.

    The ``model_verification_requested`` receiver calls it, e.g. when a ProviderModel is created.

    :param provider_model: The ProviderModel.
    """
    provider_model_id = provider_model.pk
    transaction.on_commit(lambda: verify_provider_model.delay(provider_model_id=provider_model_id))


def queue_save_learned_context_window(provider_id: int, model: str, context_window: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.provider.tasks.context_windows.save_learned_context_window`.

    The harness calls it when a model rejects a request as longer than its context window, and the rejection names
    the window, so that later prompts, in every process, compact the conversation before they send it.

    :param provider_id: The Provider's id.
    :param model: The model's name.
    :param context_window: The window, in tokens.
    """
    transaction.on_commit(
        lambda: save_learned_context_window.delay(provider_id=provider_id, model=model, context_window=context_window)
    )


__all__ = ["queue_save_learned_context_window", "queue_verify_provider", "queue_verify_provider_model"]
