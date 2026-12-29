"""
URL configuration of the vectorsearch app's web console pages.

- ``/vectorsearch/``: the list of Vectorsearches.
- ``/vectorsearch/vectorsearchs/<hashed_id>/``: the manifest page of a Vectorsearch.

The REST api is at ``/api/v1/vectorsearches/`` (:mod:`smarter.apps.backoffice.vectorsearch.api.v1.urls`), and the
endpoints that the console's React app calls are at ``/api/web/vectorsearch/``
(:mod:`smarter.apps.backoffice.vectorsearch.api.web.urls`).
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import VectorsearchDetailView
from .views.listview.view import (
    VectorsearchListView,
)

app_name = namespace


class VectorsearchReverseNames:
    """
    The url names of the vectorsearch app's console pages.

    The names of the list page's api are in
    :class:`~smarter.apps.backoffice.vectorsearch.api.web.urls.VectorsearchApiWebReverseNames`.
    """

    namespace = namespace
    """The namespace of the pages' urls."""

    detailview = to_snake_case(VectorsearchDetailView.__name__)
    """The manifest page of a Vectorsearch, by its hashed id."""

    listview = to_snake_case(VectorsearchListView.__name__)
    """The list page."""


urlpatterns = [
    path("vectorsearchs/<str:hashed_id>/", VectorsearchDetailView.as_view(), name=VectorsearchReverseNames.detailview),
    path("", VectorsearchListView.as_view(), name=VectorsearchReverseNames.listview),
]
