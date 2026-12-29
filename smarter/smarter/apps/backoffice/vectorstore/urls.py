"""
The urls of the Vectorstore app's pages in the web console, mounted at ``/vectorstore/``.

They are the list of vectorstores, and the manifest page of each.
"""

from django.urls import path

from smarter.common.utils.conversion import to_snake_case

from .const import namespace
from .views.detailview import VectorstoreDetailView
from .views.listview.view import VectorstoreListView

app_name = namespace


class VectorstoreReverseNames:
    """
    Reverse view names for the Vectorstore app's console pages.

    The endpoints that the list page's React app calls are in the web console's api:
    see :class:`smarter.apps.backoffice.vectorstore.api.web.urls.VectorstoreApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(VectorstoreDetailView.__name__)

    listview = to_snake_case(VectorstoreListView.__name__)


urlpatterns = [
    path("", VectorstoreListView.as_view(), name=VectorstoreReverseNames.listview),
    path("vectors/<str:hashed_id>/", VectorstoreDetailView.as_view(), name=VectorstoreReverseNames.detailview),
]
