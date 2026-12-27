"""
The page that lists a user's API keys, ``/authtoken/``.

It is where someone starts who wants to see which programs have access to Smarter in their name. The page belongs to the
single-page web console (ADR-035), so Django only returns the console's ``index.html``. The console displays the list of
``@smarter/authtoken-list`` at this path, and gets its rows from :mod:`smarter.apps.core.drf.views.listview.api`.

The page still has a view class of its own, so that the dashboard's global search can link to it.
:func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` finds the page of each list by comparing
the names of the two classes, here ``AuthTokenListView`` and ``AuthTokenListApiView``.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AuthTokenListView(ConsoleAppView):
    """
    Serves the web console at the API key list page, ``/authtoken/``.

    The view returns the console's ``index.html``, and the console's router displays the list. The name of the class
    must continue to match that of ``AuthTokenListApiView``, because the registry of list pages pairs the two by name.
    """
