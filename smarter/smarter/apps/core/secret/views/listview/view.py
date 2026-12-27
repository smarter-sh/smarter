"""
The Secret list page of the web console, at ``/secret/``.

A user opens it to see which credentials Smarter keeps for them, and when each one expires. The page belongs to the
single-page console (ADR-035), which renders the list of ``@smarter/secret-list``. The list gets its rows from the API
in :mod:`smarter.apps.core.secret.views.listview.api`.

The name of the view class matters: :func:`smarter.apps.core.account.api.web.listview.registry.listview_registry`
pairs the page with its list API by their class names, so that the dashboard's global search can link to the page.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class SecretListView(ConsoleAppView):
    """
    Serves the web console at the path of the Secret list, ``/secret/``.

    It returns the console's ``index.html``, and accepts only GET and HEAD requests. The page itself contains no
    Secrets, so the view checks no permission. The list requests its rows from
    :class:`~smarter.apps.core.secret.views.listview.api.SecretListApiView`, which returns only the Secrets that the
    user may read.
    """
