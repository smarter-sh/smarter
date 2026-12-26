"""
Celery tasks of the storage app, and the functions that queue them.

- :mod:`~smarter.apps.backoffice.storage.tasks.storage` defines the tasks, which provision, modify, back up, measure and
  delete app storage.
- :mod:`~smarter.apps.backoffice.storage.tasks.queue` defines the ``queue_*`` functions, the only code that queues these
  tasks (ADR-030, rule 10).

The package exports the ``queue_*`` functions, but not the tasks themselves. Importing ``queue`` also imports the task
module, which registers the tasks with Celery.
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
