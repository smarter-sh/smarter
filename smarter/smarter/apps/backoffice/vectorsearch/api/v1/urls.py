"""
Url patterns of the Vectorsearches' REST api, mounted at ``/api/v1/vectorsearches/``.

- ``/``: the list of Vectorsearches.
- ``/<id>/``: one Vectorsearch.
- ``/<id>/vectorsearch/``: the endpoint that runs a Vectorsearch.

``<id>`` is the Vectorsearch's hashed id, or its primary key, which older clients use.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.default import DefaultVectorsearchApiView
from .views.views import (
    VectorsearchListView,
    VectorsearchView,
)

app_name = namespace
BY_ID = "by_id"
"""The end of the names of the urls that have a Vectorsearch's primary key."""

BY_HASHED_ID = "by_hashed_id"
"""The end of the names of the urls that have a Vectorsearch's hashed id."""


class VectorsearchApiV1ReverseViews:
    """
    The url names of the Vectorsearches' REST api.

    Each name is that of its view class in snake case, with :data:`BY_ID` or :data:`BY_HASHED_ID` for a view that has a
    url of each form. The one exception is :attr:`default_vectorsearch_api_view_by_id`, whose name has no such end.

    .. code-block:: python

        from django.urls import reverse

        names = VectorsearchApiV1ReverseViews
        url = reverse(
            f"{names.namespace}:{names.vectorsearch_view_by_hashed_id}",
            kwargs={"hashed_id": vectorsearch.hashed_id},
        )
    """

    namespace = f"api:{namespace}:vectorsearch"
    """The full namespace of the urls."""

    vectorsearch_view_by_hashed_id = to_snake_case(VectorsearchView.__name__) + BY_HASHED_ID
    """One Vectorsearch, by its hashed id."""

    default_vectorsearch_api_view_by_hashed_id = to_snake_case(DefaultVectorsearchApiView.__name__) + BY_HASHED_ID
    """The endpoint that runs a Vectorsearch, by its hashed id."""

    default_vectorsearch_api_view_by_id = to_snake_case(DefaultVectorsearchApiView.__name__)
    """The endpoint that runs a Vectorsearch, by its primary key."""

    vectorsearch_list_view = to_snake_case(VectorsearchListView.__name__)
    """The list of Vectorsearches."""

    vectorsearch_view_by_id = to_snake_case(VectorsearchView.__name__) + BY_ID
    """One Vectorsearch, by its primary key."""


urlpatterns = [
    path("", VectorsearchListView.as_view(), name=VectorsearchApiV1ReverseViews.vectorsearch_list_view),
    # the paths by id come first: an id is also a str, so <str:hashed_id> would match it,
    # but a hashed id, which starts with 'r', never matches <int:...>.
    # --------------------------------------------------------------------------
    # paths by vectorsearch_id
    # --------------------------------------------------------------------------
    path(
        "<int:vectorsearch_id>/", VectorsearchView.as_view(), name=VectorsearchApiV1ReverseViews.vectorsearch_view_by_id
    ),
    path(
        "<int:vectorsearch_id>/vectorsearch/",
        DefaultVectorsearchApiView.as_view(),
        name=VectorsearchApiV1ReverseViews.default_vectorsearch_api_view_by_id,
    ),
    # --------------------------------------------------------------------------
    # paths by hashed_id
    # --------------------------------------------------------------------------
    path(
        "<str:hashed_id>/",
        VectorsearchView.as_view(),
        name=VectorsearchApiV1ReverseViews.vectorsearch_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/vectorsearch/",
        DefaultVectorsearchApiView.as_view(),
        name=VectorsearchApiV1ReverseViews.default_vectorsearch_api_view_by_hashed_id,
    ),
]
