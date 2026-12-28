"""
The manifest pages of an ApiConnection and of an SqlConnection, which the single-page console serves (ADR-035).

The pages are ``/connection/connections/api-connection/<hashed id>/`` and
``/connection/connections/sql-connection/<hashed id>/``. The console shows the resource's manifest in the
manifest editor, from the dashboard's resource api, :mod:`smarter.apps.backoffice.console.resource_detail`, which finds it by
its record locator if the user may read it. The pages keep their view classes and url names, which
:func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class ApiConnectionDetailView(ConsoleAppView):
    """Serve the single-page console at the url of an ApiConnection's manifest page."""


class SqlConnectionDetailView(ConsoleAppView):
    """Serve the single-page console at the url of a SqlConnection's manifest page."""
