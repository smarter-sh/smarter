"""
A Vectorstore's manifest page in the web console, ``/vectorstore/vectors/<hashed id>/`` (ADR-035).

The single-page console shows the manifest in its editor. It reads the manifest from the dashboard's resource API,
:mod:`smarter.apps.backoffice.console.resource_detail`, which finds the resource by its record locator if the user may
read it. The page keeps its own view class and url name, which
:func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class VectorstoreDetailView(ConsoleAppView):
    """Serve the single-page console at the path of a Vectorstore's manifest page."""
