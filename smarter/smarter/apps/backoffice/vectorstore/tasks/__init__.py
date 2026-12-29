"""
Celery tasks of the vectorstore app, and the functions that queue them.

- :mod:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore`: deploy, provision, undeploy, delete, snapshot,
  reconcile and maintain vectorstores.
- :mod:`~smarter.apps.backoffice.vectorstore.tasks.documents`: load and delete a vectorstore's documents.
- :mod:`~smarter.apps.backoffice.vectorstore.tasks.queue`: the ``queue_*`` functions, the one place that queues these
  tasks (ADR-030, rule 10, issue #1098).

The package exports those functions, and not the tasks, because everything else queues a task through them. Celery
Beat's schedule names its two tasks itself. Celery registers each task when it imports the package
(``autodiscover_tasks``): importing ``queue`` imports both task modules. Each task's name is
:data:`~smarter.apps.backoffice.vectorstore.const.TASK_NAME_PREFIX` and its function's name, whatever its module. Code
that runs a task synchronously, or a test, imports the task from its own module.
"""

from .queue import (
    queue_delete_vectorstore,
    queue_delete_vectorstore_document,
    queue_deploy_vectorstore,
    queue_deploy_vectorstore_check,
    queue_load_vectorstore_document,
    queue_load_vectorstore_documents,
    queue_pending_documents,
    queue_provision_vectorstore,
    queue_snapshot_vectorstore,
    queue_undeploy_vectorstore,
)

__all__ = [
    "queue_delete_vectorstore",
    "queue_delete_vectorstore_document",
    "queue_deploy_vectorstore",
    "queue_deploy_vectorstore_check",
    "queue_load_vectorstore_document",
    "queue_load_vectorstore_documents",
    "queue_pending_documents",
    "queue_provision_vectorstore",
    "queue_snapshot_vectorstore",
    "queue_undeploy_vectorstore",
]
