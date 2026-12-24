"""
Celery tasks of the visitors' profiles, which an LLMClient's ``spec.config.profile`` turns on.

- :func:`count_visitor_profile` counts a visitor's profile again after each of their votes, analyzing the content
  that they voted on as it needs to. :func:`~smarter.apps.backoffice.visitor.tasks.queue.queue_count_visitor_profile` queues it.
- :func:`purge_visitor_profiles` deletes the visitors, and their profiles, whose last visit is older than their
  LLMClient's ``retentionDays``. Celery Beat runs it daily.

See :mod:`smarter.apps.backoffice.visitor.visitors`.
"""

from smarter.apps.backoffice.visitor.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.backoffice.visitor.profiles import count_profile
from smarter.apps.backoffice.visitor.visitors import purge_expired_visitors
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.count_visitor_profile", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def count_visitor_profile(visitor_id: int) -> int:
    """
    Count a visitor's profile again, from their latest votes: see :func:`smarter.apps.backoffice.visitor.profiles.count_profile`.

    :param visitor_id: The visitor's id.
    :returns: How many traits' values the profile has, or 0 for a visitor who was forgotten in the meantime.
    """
    visitor = Visitor.objects.select_related("llmclient").filter(pk=visitor_id).first()
    if visitor is None:
        logger.info("visitor %s was forgotten before their profile was counted", visitor_id)
        return 0
    counted = count_profile(visitor)
    return counted


@app.task(
    name=f"{TASK_NAME_PREFIX}.purge_visitor_profiles", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def purge_visitor_profiles() -> int:
    """
    Delete the visitors, and their profiles, whose last visit is older than their LLMClient's retention period.

    :returns: How many visitors were deleted.
    """
    deleted = purge_expired_visitors()
    logger.info("deleted %s expired visitor profiles", deleted)
    return deleted


__all__ = ["count_visitor_profile", "purge_visitor_profiles"]
