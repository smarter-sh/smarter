"""
Django URL patterns for the customdomain app's web console pages.

- ``/customdomain/``
- ``/customdomain/custom-domains/<hashed_id>/``

The endpoints that the console's React apps call are at ``/api/web/customdomain/``
(:mod:`smarter.apps.core.customdomain.api.web.urls`).
"""

from django.urls import path

from smarter.apps.core.customdomain.views.detailview import CustomDomainDetailView
from smarter.apps.core.customdomain.views.listview.view import CustomDomainListView
from smarter.common.utils import to_snake_case

from .const import namespace

app_name = namespace


class CustomDomainReverseNames:
    """
    Reverse view names for the customdomain app's console pages.

    The endpoints that the list page's React app calls are in the web console's api:
    see :class:`smarter.apps.core.customdomain.api.web.urls.CustomDomainApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(CustomDomainDetailView.__name__)
    listview = to_snake_case(CustomDomainListView.__name__)


urlpatterns = [
    path("custom-domains/<str:hashed_id>/", CustomDomainDetailView.as_view(), name=CustomDomainReverseNames.detailview),
    path("", CustomDomainListView.as_view(), name=CustomDomainReverseNames.listview),
]
