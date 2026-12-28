"""
Provides the url names of the server log stream and of the terminal's ticket api.

- :class:`ConsoleLogsApiReverseNames`: ``/api/web/console/logs/``;
- :class:`ConsoleTerminalApiReverseNames`: ``/api/web/console/terminal/``.
"""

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
    The url name of the server log stream, at ``/api/web/console/logs/``.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ConsoleLogsApiReverseNames.namespace, ConsoleLogsApiReverseNames.stream)
    """

    namespace = f"{path_namespace}:{console_namespace}:{namespace}"

    stream = to_snake_case(stream_user_logs.__name__)


class ConsoleTerminalApiReverseNames:
    """
    The url name of the terminal's ticket api, at ``/api/web/console/terminal/``.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ConsoleTerminalApiReverseNames.namespace, ConsoleTerminalApiReverseNames.ticket)
    """

    namespace = f"{path_namespace}:{console_namespace}:{terminal_namespace}"

    ticket = to_snake_case(TerminalTicketApiView.__name__)
