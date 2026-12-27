"""
The URLs of the Custom Domain pages in the web console.

A user opens these pages to see which domains Smarter may use, whether each one is verified, and what is missing if it
isn't:

- ``/customdomain/``: the list of the user's custom domains.
- ``/customdomain/custom-domains/<hashed_id>/``: the manifest of one custom domain, including its status.

Both paths return the same document, the ``index.html`` of the single-page console, and the console's own router
displays the page. They exist in Django so that a user can open or reload a page by its address, and so that other
code can build a link to it by name, with :class:`CustomDomainReverseNames`. A row of the list, for example, contains
the address of its domain's manifest.

The pages load their data from the API at ``/api/web/customdomain/``, whose URLs are in
:mod:`smarter.apps.core.customdomain.api.web.urls`. Smarter mounts the pages only if
``smarter_settings.app_customdomain_enable`` is true.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import CustomDomainDetailView
from .views.listview.view import CustomDomainListView

app_name = namespace


class CustomDomainReverseNames:
    """
    The names of the URL patterns of the Custom Domain pages.

    Code that needs the URL of a page passes one of the names to ``reverse()``, together with ``namespace``, instead
    of writing the path itself. For example,
    :class:`~smarter.apps.core.customdomain.serializers.CustomDomainListSerializer` builds each domain's
    ``manifest_url`` from ``detailview``.

    The names of the API's URLs are in
    :class:`~smarter.apps.core.customdomain.api.web.urls.CustomDomainApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(CustomDomainDetailView.__name__)
    listview = to_snake_case(CustomDomainListView.__name__)


urlpatterns = [
    path("custom-domains/<str:hashed_id>/", CustomDomainDetailView.as_view(), name=CustomDomainReverseNames.detailview),
    path("", CustomDomainListView.as_view(), name=CustomDomainReverseNames.listview),
]
