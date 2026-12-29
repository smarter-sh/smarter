"""
Url patterns of the Proxy passthrough, mounted at ``/api/v1/proxy/`` while ``SMARTER_APP_PROXY_ENABLE`` is true.

- the root: the Proxies that the caller may use.
- ``<name>/`` and ``<name>/<path>``: the passthrough. The path is relative to the base URL of the Proxy's provider.

See :mod:`smarter.apps.backoffice.proxy.api.v1.views`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views import ProxyListView, ProxyPassthroughView

app_name = namespace


class ProxyApiV1ReverseViews:
    """
    The url names of the Proxy passthrough.

    .. code-block:: python

        from django.urls import reverse

        url = reverse(
            f"{ProxyApiV1ReverseViews.namespace}:{ProxyApiV1ReverseViews.passthrough}",
            kwargs={"name": "openai", "path": "chat/completions"},
        )
    """

    namespace = "api:v1:proxy"
    """The full namespace of the urls."""

    list_view = to_snake_case(ProxyListView.__name__)
    """The list of the Proxies that the caller may use."""

    passthrough = to_snake_case(ProxyPassthroughView.__name__)
    """A path of a Proxy's provider."""

    passthrough_root = to_snake_case(ProxyPassthroughView.__name__) + "_root"
    """A Proxy's base URL, for the provider's SDK."""


urlpatterns = [
    path("", ProxyListView.as_view(), name=ProxyApiV1ReverseViews.list_view),
    path("<str:name>/", ProxyPassthroughView.as_view(), name=ProxyApiV1ReverseViews.passthrough_root),
    path("<str:name>/<path:path>", ProxyPassthroughView.as_view(), name=ProxyApiV1ReverseViews.passthrough),
]
