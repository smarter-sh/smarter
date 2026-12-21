"""
Celery tasks of the visitors' profiles, which an LLMClient's ``spec.config.profile`` turns on.

- :func:`purge_visitor_profiles` deletes the visitors, and their profiles, whose last visit is older than their
  LLMClient's ``retentionDays``. Celery Beat runs it daily.

See :mod:`smarter.apps.prompt.visitors`.
"""

from smarter.apps.prompt.const import TASK_NAME_PREFIX
from smarter.apps.prompt.visitors import purge_expired_visitors
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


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


__all__ = ["purge_visitor_profiles"]
