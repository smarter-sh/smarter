"""
Celery tasks of the provider app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.provider.tasks.verify`: verify a Provider and its models.
- :mod:`~smarter.apps.backoffice.provider.tasks.context_windows`: keep the context window that a model's rejection
  named.
- :mod:`~smarter.apps.backoffice.provider.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.provider.tasks.<function>``
(:data:`~smarter.apps.backoffice.provider.const.TASK_NAME_PREFIX`). Anything else, e.g. a task that a test runs, is imported from
its own module.
"""

from .queue import (
    queue_save_learned_context_window,
    queue_verify_provider,
    queue_verify_provider_model,
)

__all__ = ["queue_save_learned_context_window", "queue_verify_provider", "queue_verify_provider_model"]
