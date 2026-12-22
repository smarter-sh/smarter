"""
Celery tasks that refresh MCPClients' catalogs.

- :func:`refresh_mcpclient` connects to one MCPClient's MCP server, refreshes its cached catalog, and records the
  result in the MCPClient's status. It is queued whenever an MCPClient is saved.
- :func:`refresh_mcpclients` refreshes every active MCPClient. Celery Beat runs it hourly.

A server that cannot be reached is recorded in the MCPClient's status. It is not an error of the task, so the tasks
do not retry. It is logged once, by the ``mcpclient_connection_failed`` receiver, as a warning when the MCPClient
begins failing and at INFO while it stays failing (issue #1211). Each is queued by a function of :mod:`smarter.apps.backoffice.mcpclient.tasks.queue`, never with ``.delay()``
(ADR-030, rule 10), or sent by Celery Beat.
"""

from typing import Optional

from smarter.apps.backoffice.mcpclient.caching import get_cached_catalog
from smarter.apps.backoffice.mcpclient.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.mcpclient.exceptions import (
    SmarterMCPClientConnectionError,
    SmarterMCPClientException,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.MCPCLIENT_LOGGING]
)


@app.task(name=f"{TASK_NAME_PREFIX}.refresh_mcpclient", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def refresh_mcpclient(mcpclient_id: int) -> Optional[str]:
    """
    Connect to an MCPClient's MCP server, refresh its catalog, and record the result.

    :param mcpclient_id: The id of the MCPClient.
    :returns: The MCPClient's connection status, or ``None`` if it does not exist.
    :rtype: Optional[str]
    """
    mcpclient = MCPClient.objects.select_related("credentials").filter(pk=mcpclient_id).first()
    if mcpclient is None:
        logger.warning(
            "MCPClient %s does not exist.",
            mcpclient_id,
        )
        return None
    try:
        catalog = get_cached_catalog(mcpclient, refresh=True)
        logger.info(
            "%s is connected to %s, with %s tools.",
            mcpclient.name,
            catalog.server_name,
            len(mcpclient.tools or []),
        )
    except SmarterMCPClientConnectionError as e:
        # the mcpclient_connection_failed receiver logs the failure, as a warning only when it begins.
        logger.debug(
            "%s could not connect: %s",
            mcpclient.name,
            e,
        )
    except SmarterMCPClientException as e:
        logger.warning(
            "%s could not connect: %s",
            mcpclient.name,
            e,
        )
    return mcpclient.status


@app.task(name=f"{TASK_NAME_PREFIX}.refresh_mcpclients", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def refresh_mcpclients() -> int:
    """
    Queue :func:`refresh_mcpclient` for every active MCPClient that has an endpoint, with.

    :func:`~smarter.apps.backoffice.mcpclient.tasks.queue.queue_refresh_mcpclient`.

    Celery Beat runs it hourly.

    :returns: The number of MCPClients queued.
    :rtype: int
    """
    from smarter.apps.backoffice.mcpclient.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    queued = 0
    for mcpclient in MCPClient.objects.filter(is_active=True):
        if queue.queue_refresh_mcpclient(mcpclient):
            queued += 1
    return queued


__all__ = ["refresh_mcpclient", "refresh_mcpclients"]
