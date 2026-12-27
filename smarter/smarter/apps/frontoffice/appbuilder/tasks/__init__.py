"""
Background work: App Builder's Celery tasks, and the functions that queue them.

Saving a file, generating a repository and dumping a database all take time. Celery workers do this work in the
background, so that the user and App Builder can continue without waiting.

- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.projects` saves changes to a project, and purges projects that have
  been idle for longer than the operator's retention period.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.repositories` generates a project's repository from the template.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.deboard` builds the archive with which a user exports an app from
  Smarter.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.queue` contains the ``queue_*`` functions.

**Queueing a task**

All other code queues a task by calling its ``queue_*`` function (ADR-030, rule 10). For example:

.. code-block:: python

   from smarter.apps.frontoffice.appbuilder.tasks import queue_generate_app_repository

   queue_generate_app_repository(project.pk)

The exception is ``purge_app_projects``, which Celery Beat schedules by name.
"""

from .queue import (
    queue_build_app_deboard_pack,
    queue_delete_app_file,
    queue_describe_app_project,
    queue_generate_app_repository,
    queue_save_app_apply,
    queue_save_app_file,
    queue_save_app_folder_files,
    queue_save_app_record,
    queue_save_app_secret,
    queue_withdraw_app_record,
)

__all__ = [
    "queue_build_app_deboard_pack",
    "queue_delete_app_file",
    "queue_describe_app_project",
    "queue_generate_app_repository",
    "queue_save_app_apply",
    "queue_save_app_file",
    "queue_save_app_folder_files",
    "queue_save_app_record",
    "queue_save_app_secret",
    "queue_withdraw_app_record",
]
