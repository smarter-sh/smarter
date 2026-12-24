"""
Email the Proxies' month-end usage report to its distribution lists, on the 1st of each month.

Celery Beat sends :func:`send_month_end_reports` early on the 1st of each month, UTC
(``smarter.workers.celerybeat``). Nothing else queues it: the ``send_month_end_reports`` management command sends the
reports on demand. The task is not retried, because a retry after a list was sent would wait out the same failure;
the lists that did not receive the month's report receive it the next time that the task or the command runs.
"""

from datetime import timezone as dt_timezone

from django.utils import timezone

from smarter.apps.backoffice.proxy.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.proxy.reports.month_end import previous_month
from smarter.apps.backoffice.proxy.reports.month_end_delivery import (
    MonthEndOutcome,
    deliver_month_end_reports,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.send_month_end_reports",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def send_month_end_reports() -> int:
    """
    Email the report of the month that just ended to every active Proxy report distribution list.

    :returns: How many lists received it.
    """
    today = timezone.now().astimezone(dt_timezone.utc).date()
    month = previous_month(today)
    deliveries = deliver_month_end_reports(month)
    sent = 0
    for delivery in deliveries:
        if delivery.outcome == MonthEndOutcome.SENT:
            sent += 1
    logger.info("emailed the report of %s to %d of %d Proxy report distribution lists.", month, sent, len(deliveries))
    return sent
