"""Reverse names for the server log stream and the terminal's ticket api, in the web console's api."""

from smarter.apps.backoffice.console.const import namespace as console_namespace
from smarter.apps.backoffice.console.views.terminal_emulator.const import (
    namespace,
    terminal_namespace,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

from .streams import (
    stream_user_logs,
)
from .tickets import (
    TerminalTicketApiView,
)


class ConsoleLogsApiReverseNames:
    """
    Reverse view names for the server log stream, at ``/api/web/console/logs/``.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ConsoleLogsApiReverseNames.namespace, ConsoleLogsApiReverseNames.stream)
    """

    namespace = f"{path_namespace}:{console_namespace}:{namespace}"

    stream = to_snake_case(stream_user_logs.__name__)


class ConsoleTerminalApiReverseNames:
    """
    Reverse view names for the terminal's ticket api, at ``/api/web/console/terminal/``.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ConsoleTerminalApiReverseNames.namespace, ConsoleTerminalApiReverseNames.ticket)
    """

    namespace = f"{path_namespace}:{console_namespace}:{terminal_namespace}"

    ticket = to_snake_case(TerminalTicketApiView.__name__)
