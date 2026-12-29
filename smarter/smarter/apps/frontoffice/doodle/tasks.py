"""
The Doodle app's Celery task, which plans the doodles and asks the Smarter Doodle Editor about new days.

:func:`plan_doodles` plans the doodles of every region a week ahead, from the calendar, asks the Smarter Doodle Editor
about each new day (:mod:`smarter.apps.frontoffice.doodle.editor`), and deletes the old ones. Celery Beat runs it every
six hours.
"""

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from . import editor, planner
from .const import PLANNING_DAYS, TASK_NAME_PREFIX

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.DOODLE_LOGGING]
)


@app.task(name=f"{TASK_NAME_PREFIX}.plan_doodles", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def plan_doodles(days: int = PLANNING_DAYS) -> int:
    """
    Plan the doodles of every region, ``days`` days ahead, and let the editor choose those of new days.

    :param days: How many days ahead to plan.
    :returns: The number of doodles planned.
    """
    logger.info("planning the doodles %s days ahead.", days)
    planned = planner.plan_doodles(days=days)
    window = planner.planning_window(days=days)
    edited = editor.edit_days(window)
    logger.info("the Smarter Doodle Editor chose the doodles of %s days.", edited)
    return planned


__all__ = ["plan_doodles"]
