"""
URL configuration of the terminal's ticket api, mounted at ``/api/web/console/terminal/``.

The route, ``ticket/``, is always registered, and answers with a 404 while
``smarter_settings.app_console_terminal_enable`` is off, and to every signed-in user but a superuser. See
:func:`..enabled.require_terminal`.

The single-page console calls the endpoint with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.console.views.terminal_emulator.const import (
    terminal_namespace,
)
from smarter.apps.backoffice.console.views.terminal_emulator.enabled import (
    require_terminal,
)

from .names import (
    ConsoleTerminalApiReverseNames,
)
from .tickets import (
    TerminalTicketApiView,
)

app_name = terminal_namespace


urlpatterns = [
    path(
        "ticket/",
        require_terminal(TerminalTicketApiView.as_view()),
        name=ConsoleTerminalApiReverseNames.ticket,
    ),
]
