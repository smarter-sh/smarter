"""
A Custom Domain's manifest page, ``/customdomain/custom-domains/<hashed id>/``, which the single-page console serves (ADR-035).

The console shows the resource's manifest in the manifest editor, from the dashboard's resource api,
:mod:`smarter.apps.backoffice.dashboard.resource_detail`, which finds it by its record locator if the user may read it. The page
keeps its view class and url name, which :func:`smarter.apps.backoffice.dashboard.console_pages.console_paths` reverses.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class CustomDomainDetailView(ConsoleAppView):
    """A Custom Domain's manifest page: the single-page console's, at the path that Django served it at."""
