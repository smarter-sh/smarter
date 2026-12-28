"""
Provides the url name of the Terminal page, in :class:`DashboardTerminalReverseNames`.

Other code reverses the page's url with it, e.g. the sidebar's links in
:mod:`smarter.apps.backoffice.console.context_processors`.
"""

from smarter.common.utils import to_snake_case

from .const import (
    terminal_namespace,
)
from .reactapp import (
    TerminalEmulatorView,
)


class DashboardTerminalReverseNames:
    """
    The names of the Terminal page.

    Its ticket api is in the web console's api: see
    :class:`smarter.apps.backoffice.console.views.terminal_emulator.api.names.ConsoleTerminalApiReverseNames`.
    """

    namespace = terminal_namespace

    terminal_emulator_view = to_snake_case(TerminalEmulatorView.__name__)
