"""
The URL of the infrastructure app's page in the web console.

- ``/infrastructure/``: the Infrastructure Resource list, which shows the ledger of cloud resources to superusers.

:mod:`smarter.urls.console` mounts the URL. The page loads its data from ``/api/web/infrastructure/``, whose URLs are in
:mod:`smarter.apps.core.infrastructure.api.web.urls`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.listview import InfrastructureResourceListView

app_name = namespace


class InfrastructureReverseNames:
    """
    The names of the URL patterns of the infrastructure app's console pages.

    Code that needs the URL of a page, such as the web console's sidebar, passes one of the names to
    :func:`~smarter.lib.django.shortcuts.reverse`, together with ``namespace``, instead of writing the path itself. The
    names of the API that the page calls are in
    :class:`smarter.apps.core.infrastructure.api.web.urls.InfrastructureApiWebReverseNames`.
    """

    namespace = namespace

    listview = to_snake_case(InfrastructureResourceListView.__name__)


urlpatterns = [
    path("", InfrastructureResourceListView.as_view(), name=InfrastructureReverseNames.listview),
]
