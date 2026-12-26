"""
The Celery task that builds the archive with which a user exports an app from Smarter.

The archive's contents are private to the user, so only ids are logged.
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
