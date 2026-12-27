"""
The page that shows the manifest of an API key, ``/authtoken/<key id>/``.

A manifest describes a key in YAML: its name and purpose, its owner, whether it is active, and the networks from which
it may be used. A user opens the page to read it, or to change the key by editing it. The token isn't in it.

The page belongs to the single-page web console (ADR-035), so Django only returns the console's ``index.html``. The
console then gets the manifest from :mod:`smarter.apps.backoffice.console.resource_detail`, which finds the key by its
record locator, if the user may read it.

The page still has a view class and a URL name of its own, because
:func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses the name to link to the page.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AuthTokenDetailView(ConsoleAppView):
    """
    Serves the web console at an API key's manifest page, ``/authtoken/<key id>/``.

    The view returns the console's ``index.html``, whatever the key id, and the console's router displays the page. The
    view does not check whether the key exists or whether the user may read it: the API from which the console gets the
    manifest does.
    """
