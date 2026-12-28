"""
URL configuration of the server log stream, mounted at ``/api/web/console/logs/``.

The Prompt Passthrough's Server Logs tab and Smarter Chat's Console in the workbench read the stream, at ``stream/``:
see :func:`.api.streams.stream_user_logs`.

Two settings control it:

- ``SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE``: while it is false, the route isn't registered, and a message is logged;
- the ``ENABLE_WEB_CONSOLE_SERVER_LOGS`` waffle switch: while it is off, the registered route answers with a 404. See
  :func:`.enabled.require_server_logs`.

The single-page console calls the endpoint with the browser's Django session. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.common.conf import smarter_settings
from smarter.common.mixins import SmarterReadyState
from smarter.lib import logging

from .api.names import (
    ConsoleLogsApiReverseNames,
)
from .api.streams import (
    stream_user_logs,
)
from .const import namespace
from .enabled import (
    require_server_logs,
)

app_name = namespace
logger = logging.getSmarterLogger(__name__)


urlpatterns = []

if smarter_settings.app_console_server_logs_enable:
    urlpatterns.append(
        path("stream/", require_server_logs(stream_user_logs), name=ConsoleLogsApiReverseNames.stream),
    )

    logger.debug(
        "Server logs app url endpoint is %s. Set env 'SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE' to 'false' to disable.",
        SmarterReadyState.READY,
    )
else:
    logger.info(
        "Server logs app is %s. Set env 'SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE' to 'true' to enable the server logs endpoint at /api/web/console/logs/.",
        SmarterReadyState.NOT_READY,
    )
