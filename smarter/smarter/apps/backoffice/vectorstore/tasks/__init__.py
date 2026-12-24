"""
Celery tasks of the vectorstore app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore`: deploy, provision, undeploy, delete, snapshot, reconcile and
  maintain vectorstores.
- :mod:`~smarter.apps.backoffice.vectorstore.tasks.documents`: load and delete a vectorstore's documents.
- :mod:`~smarter.apps.backoffice.vectorstore.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098).

Every task is queued through those functions and nothing else, so they, and not the tasks, are what this package
exports. Celery registers each task when it imports the package (``autodiscover_tasks``): importing ``queue``
imports both task modules, Celery Beat's tasks included. Each task names itself
``smarter.apps.backoffice.vectorstore.tasks.<function>`` (:data:`~smarter.apps.backoffice.vectorstore.const.TASK_NAME_PREFIX`), whatever its
module. Code that runs a task synchronously, or a test, imports the task from its own module.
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
    "queue_undeploy_vectorstore",
]
