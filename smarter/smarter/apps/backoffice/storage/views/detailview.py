"""
The manifest pages of a Database and of a FileStore, which the single-page console serves (ADR-035).

The console shows the resource's manifest in the manifest editor, from the dashboard's resource api,
:mod:`smarter.apps.backoffice.console.resource_detail`, which finds it by its record locator if the user may read it.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class DatabaseDetailView(ConsoleAppView):
    """A Database's manifest page."""


class FileStoreDetailView(ConsoleAppView):
    """A FileStore's manifest page."""
