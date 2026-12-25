"""
Celery tasks of the App Builder app, and how everything else queues them.

- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.projects`: save what App Builder writes in a project, and delete the
  projects that nobody has worked on for longer than the operator keeps them.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.deboard`: make the file with which a person takes their app out of
  Smarter.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.repositories`: generate a project's repository from
  smarter-cookiecutter.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks.queue`: the ``queue_*`` functions, the one place that queues these
  tasks (ADR-030, rule 10). Celery Beat sends ``purge_app_projects`` by its name.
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
