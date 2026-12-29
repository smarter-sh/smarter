"""
An Orchestrator's manifest page, ``/orchestrator/orchestrators/<hashed_id>/``, in the web console.

The single-page console serves it (ADR-035). It shows the manifest in the manifest editor, from the console's resource
api, :mod:`smarter.apps.backoffice.console.resource_detail`, which finds the Orchestrator by its record locator if the
user may read it. The page keeps its view class and url name, which
:func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class OrchestratorDetailView(ConsoleAppView):
    """An Orchestrator's manifest page: the single-page console's, at the path that Django served it at."""
