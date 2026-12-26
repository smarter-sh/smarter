"""
Web console manifest pages for Databases and FileStores.

Both paths are served by the single-page console (ADR-035), which displays the resource in its manifest editor. The
console retrieves the manifest from the resource detail API (:mod:`smarter.apps.backoffice.console.resource_detail`),
which looks up the resource by its record locator, and verifies that the user has permission to read it.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class DatabaseDetailView(ConsoleAppView):
    """The manifest page of a Database."""


class FileStoreDetailView(ConsoleAppView):
    """The manifest page of a FileStore."""
