"""
The Custom Domain list page of the web console, at ``/customdomain/``.

A user opens it to see which domains Smarter may serve applications on, and whether each is verified. The page belongs
to the single-page console (ADR-035), which renders the list of ``@smarter/custom-domain-list``. The list gets its
rows from the API in :mod:`smarter.apps.core.customdomain.views.listview.api`.

The name of the view class matters: :func:`smarter.apps.core.account.api.web.listview.registry.listview_registry`
pairs the page with its list API by their class names, so that the dashboard's global search can link to the page.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class CustomDomainListView(ConsoleAppView):
    """
    Serves the web console at the path of the Custom Domain list, ``/customdomain/``.

    It returns the console's ``index.html``, and accepts only GET and HEAD requests. The view itself checks no
    permission. The list requests its rows from
    :class:`~smarter.apps.core.customdomain.views.listview.api.CustomDomainListApiView`, which returns only the custom
    domains that the user may read.
    """
