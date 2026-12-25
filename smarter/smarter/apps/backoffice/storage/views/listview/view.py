"""
The Database list page, ``/storage/``, and the FileStore list page, ``/storage/file-stores/``.

The single-page console serves both (ADR-035), and each list calls its list api,
:mod:`smarter.apps.backoffice.storage.views.listview.api`. Each page is named after its api, by which
:func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` pairs the two for the global search.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class DatabaseListView(ConsoleAppView):
    """The Database list page."""


class FileStoreListView(ConsoleAppView):
    """The FileStore list page."""
