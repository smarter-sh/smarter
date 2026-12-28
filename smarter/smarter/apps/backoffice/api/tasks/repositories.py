"""
Celery tasks for the Apply page's batch apply of a GitHub repository.

Each is queued by a function of :mod:`smarter.apps.backoffice.api.tasks.queue`, never with ``.delay()`` (ADR-030, rule
10), or sent by Celery Beat.
"""

from smarter.apps.backoffice.api.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


@app.task(name=f"{TASK_NAME_PREFIX}.apply_repository", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def apply_repository(run_id: int) -> str:
    """
    Run the Apply page's batch apply of a GitHub repository.

    :func:`~smarter.apps.backoffice.api.repositories.apply.run_repository_apply` does the work: it clones the
    repository, applies each of its manifests as the user who started the run, and records each result in the run's
    rows, which the web console reads. The task is not retried: a failure is recorded in the run, and the user can start
    another. :func:`~smarter.apps.backoffice.api.tasks.queue.queue_apply_repository` queues it.

    :param run_id: The id of the :class:`~smarter.apps.backoffice.api.models.RepositoryApply`.
    :returns: The run's status, e.g. ``finished``.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.api.repositories.apply import (
        run_repository_apply,
    )

    logger.info("batch apply %s", run_id)
    run = run_repository_apply(run_id)
    return str(run.status)


__all__ = ["apply_repository"]
