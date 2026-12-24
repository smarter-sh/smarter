"""
Celery tasks of the catalog app, and how everything else queues them.

- :mod:`~smarter.apps.frontoffice.catalog.tasks.load`: load one Catalog's contents from its source, or queue the loads
  of every Catalog that is due.
- :mod:`~smarter.apps.frontoffice.catalog.tasks.queue`: the ``queue_*`` functions, the one place that queues these
  tasks (ADR-030, rule 10). Celery Beat sends ``load_due_catalogs`` by its name.

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.catalog.tasks.<function>``
(:data:`~smarter.apps.frontoffice.catalog.const.TASK_NAME_PREFIX`).
"""

from .queue import queue_load_catalog

__all__ = ["queue_load_catalog"]
