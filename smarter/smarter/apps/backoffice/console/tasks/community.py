"""
Celery tasks that keep the dashboard's news of The Smarter Project up to date.

Celery Beat sends them, by their names. See :mod:`smarter.apps.backoffice.console.dashboard.community`.
"""

from smarter.apps.backoffice.console.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.console.dashboard.community.slack import (
    refresh_slack_activity as refresh_cached_slack_activity,
)
from smarter.apps.backoffice.console.dashboard.const import COMMUNITY_ITEMS
from smarter.apps.core.infrastructure.exceptions import SlackServiceError
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


@app.task(
    name=f"{TASK_NAME_PREFIX}.refresh_slack_activity",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def refresh_slack_activity() -> int:
    """
    Top-level Celery task that reads the Slack channel's newest messages, and caches them for the dashboard.

    Calls :func:`smarter.apps.backoffice.console.dashboard.community.slack.refresh_slack_activity`, in the worker, which holds the Slack
    bot token. Scheduled every five minutes via Celery Beat. It isn't retried: the next run tries again.

    :returns: How many messages were cached.
    """
    try:
        cached = refresh_cached_slack_activity(COMMUNITY_ITEMS)
    except SlackServiceError as e:
        logger.warning("the Slack channel's newest messages could not be read: %s", e)
        return 0
    return cached


__all__ = ["refresh_slack_activity"]
