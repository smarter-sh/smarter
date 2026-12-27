"""
The page of one custom domain in the web console, at ``/customdomain/custom-domains/<hashed_id>/``.

A user opens it from the Custom Domain list, for example to copy the name servers of a domain that isn't verified yet
out of the manifest's ``status``, or to change its description.

The page belongs to the single-page console (ADR-035), which shows the custom domain's manifest in the manifest
editor. The console gets the manifest from the API in :mod:`smarter.apps.backoffice.console.resource_detail`, which
finds the resource by its record locator, if the user may read it.

The page has a Django view so that it keeps its URL name, which
:func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class CustomDomainDetailView(ConsoleAppView):
    """
    Serves the web console at the path of a custom domain's manifest, ``/customdomain/custom-domains/<hashed_id>/``.

    It returns the console's ``index.html``, whatever the ``hashed_id``, and accepts only GET and HEAD requests. The
    view itself checks no permission: the console's router displays the page, and the API that supplies the manifest
    checks whether the user may read the custom domain.
    """
