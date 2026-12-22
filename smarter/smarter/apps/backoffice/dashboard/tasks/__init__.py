"""
Celery tasks of the dashboard app.

- :mod:`~smarter.apps.backoffice.dashboard.tasks.community`: read the Slack channel's newest messages, for the dashboard's
  Latest Runtime Activity widget.

Celery Beat sends every one of them, by its name, ``smarter.apps.dashboard.tasks.<function>``
(:data:`~smarter.apps.backoffice.dashboard.const.TASK_NAME_PREFIX`), and nothing queues them, so the app has no ``queue``
module, and this package exports no task. A test imports a task from its own module.
"""

# Celery registers a task when its module is imported. Celery Beat sends every task of these modules.
from . import community  # noqa: F401

__all__: list[str] = []
