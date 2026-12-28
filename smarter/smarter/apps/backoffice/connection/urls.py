"""
The urls of the Connection app's pages in the web console, below ``/connection/``.

- ``/connection/`` lists the connections that the user may read.
- ``/connection/connections/sql-connection/<hashed id>/`` shows the manifest of a SqlConnection.
- ``/connection/connections/api-connection/<hashed id>/`` shows the manifest of an ApiConnection.

The single-page console renders all three. The endpoints that it calls for the list are in
:mod:`smarter.apps.backoffice.connection.api.web.urls`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import (
    ApiConnectionDetailView,
    SqlConnectionDetailView,
)
from .views.listview.view import ConnectionListView

app_name = namespace


class ConnectionReverseNames:
    """
    The names of the url patterns of the Connection app's console pages.

    Reverse a page's url with these names rather than with a literal string:

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        reverse(ConnectionReverseNames.namespace, ConnectionReverseNames.listview)  # "/connection/"

    The endpoints of the web console's api have their own names: see
    :class:`smarter.apps.backoffice.connection.api.web.urls.ConnectionApiWebReverseNames`.
    """

    namespace = namespace

    sql_detailview = to_snake_case(SqlConnectionDetailView.__name__)
    api_detailview = to_snake_case(ApiConnectionDetailView.__name__)
    listview = to_snake_case(ConnectionListView.__name__)


urlpatterns = [
    path("", ConnectionListView.as_view(), name=ConnectionReverseNames.listview),
    path(
        "connections/sql-connection/<str:hashed_id>/",
        SqlConnectionDetailView.as_view(),
        name=ConnectionReverseNames.sql_detailview,
    ),
    path(
        "connections/api-connection/<str:hashed_id>/",
        ApiConnectionDetailView.as_view(),
        name=ConnectionReverseNames.api_detailview,
    ),
]
