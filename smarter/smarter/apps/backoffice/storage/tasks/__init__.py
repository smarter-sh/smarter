"""
Celery tasks of the storage app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.storage.tasks.storage`: create, change, back up, measure and delete apps' storage.
- :mod:`~smarter.apps.backoffice.storage.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10).

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that Celery
registers its tasks.
"""

from .queue import (
    queue_backup_database,
    queue_delete_storage_data,
    queue_email_database_backup,
    queue_measure_storage,
    queue_provision_database,
    queue_record_storage_use,
    queue_remove_database,
    queue_remove_files,
    queue_run_database_scripts,
)

__all__ = [
    "queue_backup_database",
    "queue_delete_storage_data",
    "queue_email_database_backup",
    "queue_measure_storage",
    "queue_provision_database",
    "queue_record_storage_use",
    "queue_remove_database",
    "queue_remove_files",
    "queue_run_database_scripts",
]
