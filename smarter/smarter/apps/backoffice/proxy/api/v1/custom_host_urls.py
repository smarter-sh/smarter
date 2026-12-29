"""
URL configuration of a Proxy's custom host, ``https://<name>.<domain>/``.

:class:`~smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware` gives it to a request for a Proxy's
custom host, in place of the web console's. Every path is the Proxy's: the root of the host is the provider's
base URL, so ``https://openai.llm.example.com/chat/completions`` is forwarded to
``<baseUrl>chat/completions``. The host names the Proxy, so the urls don't: their ``name`` is empty. See
:class:`~smarter.apps.backoffice.proxy.api.v1.views.ProxyCustomHostPassthroughView`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .views import ProxyCustomHostPassthroughView


class ProxyCustomHostReverseViews:
    """The url names of a Proxy's custom host, which are reversed against this urlconf."""

    passthrough = to_snake_case(ProxyCustomHostPassthroughView.__name__)
    """A path of the Proxy's provider."""

    passthrough_root = to_snake_case(ProxyCustomHostPassthroughView.__name__) + "_root"
    """The root of the host: the provider's base URL."""


urlpatterns = [
    path("", ProxyCustomHostPassthroughView.as_view(), {"name": ""}, name=ProxyCustomHostReverseViews.passthrough_root),
    path(
        "<path:path>",
        ProxyCustomHostPassthroughView.as_view(),
        {"name": ""},
        name=ProxyCustomHostReverseViews.passthrough,
    ),
]
