"""
Provides the url namespaces of the server logs and of the Terminal page.

Both features are in this package, but each has its own setting, urls and namespace. The terminal's limits, e.g. how
long a session can last, are in :mod:`smarter.apps.backoffice.console.views.terminal_emulator.api.const`.
"""

namespace = "logs"
"""The url namespace of the server logs, whose log stream the Prompt Passthrough's Server Logs tab reads."""

terminal_namespace = "terminal"
"""The url namespace of the Terminal page and its ticket api."""
