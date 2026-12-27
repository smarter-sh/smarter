"""
The URLs of the infrastructure app's endpoints in the web console's API.

- ``/api/web/infrastructure/listview/``: a page of the ledger of cloud resources, with a summary of the whole ledger.
  See :class:`~smarter.apps.core.infrastructure.views.listview.InfrastructureResourceListApiView`.

The Infrastructure Resource list of the web console calls the endpoint with the browser's Django session and CSRF token.
:mod:`smarter.apps.backoffice.api.web` mounts the URLs. For the architecture of the console's pages, see
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.infrastructure.const import namespace
from smarter.apps.core.infrastructure.views.listview import (
    InfrastructureResourceListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

app_name = namespace


class InfrastructureApiWebReverseNames:
    """
    The names of the URL patterns of the infrastructure app's endpoints in the web console's API.

    Code that needs the URL of an endpoint passes one of the names to :func:`~smarter.lib.django.shortcuts.reverse`,
    together with ``namespace``, instead of writing the path itself:

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(InfrastructureApiWebReverseNames.namespace, InfrastructureApiWebReverseNames.listview)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(InfrastructureResourceListApiView.__name__)


urlpatterns = [
    path(
        "listview/",
        InfrastructureResourceListApiView.as_view(),
        name=InfrastructureApiWebReverseNames.listview,
    ),
]
