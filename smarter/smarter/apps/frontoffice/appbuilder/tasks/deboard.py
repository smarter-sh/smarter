"""
Building the archive: the Celery task that exports an app from Smarter.

Dumping an app's databases may take several minutes, which is too long for a web request. When the user requests an
archive, the web console's API queues :func:`build_app_deboard_pack`. The task calls
:func:`~smarter.apps.frontoffice.appbuilder.deboard.archive.build_pack`, which builds the archive, and saves the
progress in Redis at the start of each step, so that the page can display it.

**When the task fails**

The task records the failure, and does not retry. The user can request a new archive. If the user can correct the
problem, for example a Secret that they deleted, the page displays the reason. For any other exception, the page
displays only that the archive failed, and the log contains the exception.

**Privacy**

The archive's contents are private to the user. The task identifies the project and the archive by their ids, and the
signal of a failure contains only the class name of the exception.
"""

from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.frontoffice.appbuilder.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.appbuilder.deboard.archive import build_pack
from smarter.apps.frontoffice.appbuilder.deboard.state import (
    PackStep,
    pack_of,
    save_pack,
)
from smarter.apps.frontoffice.appbuilder.models import AppProject
from smarter.apps.frontoffice.appbuilder.signals import (
    app_deboard_failed,
    app_deboard_succeeded,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

QUEUE = smarter_settings.app_llmclient_tasks_celery_task_queue
"""The Celery queue of the task."""


def announce_failure(project_id: int, pack_id: str, error: Exception) -> None:
    """
    Send the signal that an archive could not be built.

    The signal includes only the class name of the exception, because its message may contain the user's data.

    :param project_id: The project's id.
    :param pack_id: The archive's id.
    :param error: The exception.
    """
    name = type(error).__name__
    app_deboard_failed.send(sender=build_app_deboard_pack, project_id=project_id, pack_id=pack_id, error=name)


@app.task(name=f"{TASK_NAME_PREFIX}.build_app_deboard_pack", queue=QUEUE)
def build_app_deboard_pack(project_id: int, pack_id: str) -> bool:
    """
    Build a project's Deboard archive, and record each step, so that the project page can display the progress.

    A failure is recorded in the archive's state and not retried: the user can request a new archive.

    :param project_id: The project's id.
    :param pack_id: The archive's id. The task does nothing if the archive is already finished, or if the user has since
        requested another one.
    :returns: True if the archive is ready.
    """
    pack = pack_of(project_id)
    project = AppProject.objects.filter(pk=project_id).first()
    if project is None or pack is None or pack.pack_id != pack_id or not pack.is_unfinished:
        logger.warning("project %s: its download %s isn't waited for", project_id, pack_id)
        return False
    # reset the lists, which an interrupted attempt may have partially filled.
    pack = pack.model_copy(update={"databases": [], "file_stores": [], "left_out": []})

    def report(step: PackStep) -> None:
        """
        Record the step that has started, so that the project page can display it.

        :param step: The step.
        """
        pack.status = "running"
        pack.step = step
        save_pack(project_id, pack)

    try:
        build_pack(project, pack, report)
    except AppStorageRefusedError as e:
        # the user can correct this problem, e.g. a Secret that they deleted, so save its message.
        logger.warning("project %s: its download was refused", project_id)
        pack.status = "failed"
        pack.problem = e.message
        save_pack(project_id, pack)
        announce_failure(project_id, pack_id, e)
        return False
    # record any failure, because the page polls until the state is final. pylint: disable=broad-exception-caught
    except Exception as e:
        logger.exception("project %s: its download failed", project_id)
        pack.status = "failed"
        save_pack(project_id, pack)
        announce_failure(project_id, pack_id, e)
        return False
    pack.status = "ready"
    pack.step = ""
    save_pack(project_id, pack)
    app_deboard_succeeded.send(
        sender=build_app_deboard_pack, project_id=project_id, pack_id=pack_id, size_bytes=pack.size_bytes
    )
    return True


__all__ = ["build_app_deboard_pack"]
