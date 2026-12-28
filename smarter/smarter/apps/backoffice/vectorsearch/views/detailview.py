"""
The web console's manifest page of a Vectorsearch, ``/vectorsearch/vectorsearchs/<hashed id>/``.

The single-page console serves it (ADR-035), and displays the resource in its manifest editor. The console retrieves the
manifest from the resource detail api (:mod:`smarter.apps.backoffice.console.resource_detail`), which finds the resource
by its record locator if the user may read it. :func:`smarter.apps.backoffice.console.console_pages.console_paths`
reverses the page's url name.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class VectorsearchDetailView(ConsoleAppView):
    """The manifest page of a Vectorsearch."""
