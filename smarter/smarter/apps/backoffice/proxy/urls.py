"""
Url patterns of the Proxy app's web console pages, mounted at ``/proxy/``.

They are the Proxy list, a Proxy's manifest page, and the Prompt Passthrough page. The passthrough itself is at
``/api/v1/proxy/``: see :mod:`smarter.apps.backoffice.proxy.api.v1.urls`.
"""

from django.urls import path

from smarter.common.utils.conversion import to_snake_case

from .const import namespace
from .views.detailview import ProxyDetailView
from .views.listview.view import ProxyListView
from .views.passthrough import ProxyPassthroughPageView

app_name = namespace


class ProxyReverseNames:
    """
    The url names of the Proxy app's web console pages.

    The endpoints that the pages call have names of their own:
    :class:`smarter.apps.backoffice.proxy.api.web.urls.ProxyApiWebReverseNames`.
    """

    namespace = namespace
    """The namespace of the urls."""

    detailview = to_snake_case(ProxyDetailView.__name__)
    """A Proxy's manifest page."""

    listview = to_snake_case(ProxyListView.__name__)
    """The Proxy list page."""

    passthrough = to_snake_case(ProxyPassthroughPageView.__name__)
    """The Prompt Passthrough page."""


urlpatterns = [
    path("", ProxyListView.as_view(), name=ProxyReverseNames.listview),
    path("proxies/<str:hashed_id>/", ProxyDetailView.as_view(), name=ProxyReverseNames.detailview),
    path("passthrough/", ProxyPassthroughPageView.as_view(), name=ProxyReverseNames.passthrough),
]
