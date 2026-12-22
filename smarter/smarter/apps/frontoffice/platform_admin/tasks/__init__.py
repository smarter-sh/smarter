"""
Celery tasks of the platform_admin app.

- :mod:`~smarter.apps.frontoffice.platform_admin.tasks.llm_prices`: keep the LLM prices up to date.

Celery Beat sends every one of them, by its name, and nothing queues them, so the app has no ``queue`` module, and
this package exports no task. A test imports a task from its own module.

Each task names itself ``smarter.apps.account.tasks.<function>``
(:data:`~smarter.apps.frontoffice.platform_admin.const.TASK_NAME_PREFIX`), the name that it had in the account app.
"""

# Celery registers a task when its module is imported. Celery Beat sends every task of this module.
from . import llm_prices  # noqa: F401

__all__: list[str] = []
