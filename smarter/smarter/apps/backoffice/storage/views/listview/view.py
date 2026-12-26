"""
Web console list pages for Databases, at ``/storage/``, and FileStores, at ``/storage/file-stores/``.

Both paths are served by the single-page console (ADR-035), which retrieves the rows from the list endpoints in
:mod:`smarter.apps.backoffice.storage.views.listview.api`.

The name of each view class must correspond to that of its API view, e.g. ``DatabaseListView`` and
``DatabaseListApiView``, because :func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` uses the
names to pair them for the global search.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class DatabaseListView(ConsoleAppView):
    """The list page for Databases."""


class FileStoreListView(ConsoleAppView):
    """The list page for FileStores."""
