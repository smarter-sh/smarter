# pylint: disable=W0613
"""
The web console's Proxy passthrough: the Prompt Passthrough page's api.

The Proxy passthrough itself, ``/api/v1/proxy/<name>/<path>``, accepts only a Smarter API key, so that cross-site
requests can't reach it. The web console's Prompt Passthrough page signs in with the browser's Django session instead,
so it sends its requests here, with the session and its CSRF token, as every other console api does:

The page lists the Proxies with the Proxy app's own list api, ``/api/web/proxy/listview/`` (see
:mod:`smarter.apps.backoffice.proxy.views.listview.api`), and sends its requests here:

- ``GET|POST /api/web/proxy/passthrough/<name>/<path>``: forward the request through the named Proxy, with
  :class:`~smarter.apps.backoffice.proxy.services.forwarder.ProxyForwarder`, exactly as ``/api/v1/proxy/`` does: the
  same budget checks and charges, allowed paths and signals.

Only the headers in :data:`FORWARDED_HEADERS` are forwarded: the browser's own, e.g. its cookies, referer, origin and
user agent, never reach the provider.
"""

from django.http import HttpRequest, JsonResponse
from django.http.response import HttpResponseBase

from smarter.apps.backoffice.proxy.exceptions import ProxyError
from smarter.apps.backoffice.proxy.services import ProxyForwarder, resolve_proxy
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

FORWARDED_HEADERS = ("content-type", "accept")
"""The browser's request headers that are forwarded to the provider.

The Proxy adds the provider's own.
"""


def forwarded_headers(request: HttpRequest) -> dict[str, str]:
    """
    Return the browser's request headers to forward: only those in :data:`FORWARDED_HEADERS`.

    :param request: The browser's request.
    :returns: The headers, by name.
    """
    headers: dict[str, str] = {}
    for name in FORWARDED_HEADERS:
        value = request.headers.get(name)
        if value:
            headers[name] = value
    return headers


class ProxyWebPassthroughView(SmarterAuthenticatedNeverCachedWebView):
    """
    Forward the Prompt Passthrough page's request through a Proxy, and return the provider's response, as it is.

    The request runs as the view's :attr:`user_profile`: for a session, the profile of the account that the user
    chose in the web console, which is charged for it. Smarter's own errors, e.g. an unknown Proxy or a path that it
    doesn't allow, are JSON, as ``/api/v1/proxy/`` returns them.
    """

    def passthrough(self, request: HttpRequest, name: str, path: str) -> HttpResponseBase:
        """
        Forward the request through the named Proxy.

        :param request: The browser's request, whose method, query string and body are forwarded.
        :param name: The Proxy's name, from the url.
        :param path: The provider's api path, after the Proxy's name, from the url.
        :returns: The provider's response, or a JSON error.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return JsonResponse({"error": "User profile not found."}, status=403)
        try:
            proxy = resolve_proxy(name, user_profile)
            forwarder = ProxyForwarder(proxy, user_profile)
            response = forwarder.forward(
                method=request.method or "POST",
                path=path,
                query_string=request.META.get("QUERY_STRING", ""),
                headers=forwarded_headers(request),
                body=request.body,
            )
        except ProxyError as e:
            logger.info("Proxy %s refused path %s: %s", name, path, e.code)
            return JsonResponse(e.to_dict(), status=e.status)
        return response

    # A provider's stream is a StreamingHttpResponse, which the base class's get() doesn't declare.
    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:  # type: ignore[override]
        """
        Forward a GET request, e.g. a provider's model list: see :meth:`passthrough`.

        :param request: The request.
        :param kwargs: The url's ``name``, the Proxy's name, and ``path``, the provider's api path.
        :returns: The provider's response.
        """
        name = kwargs["name"]
        path = kwargs.get("path", "")
        return self.passthrough(request, name, path)

    def post(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Forward a POST request, e.g. a chat completion: see :meth:`passthrough`.

        :param request: The request.
        :param kwargs: The url's ``name``, the Proxy's name, and ``path``, the provider's api path.
        :returns: The provider's response.
        """
        name = kwargs["name"]
        path = kwargs.get("path", "")
        return self.passthrough(request, name, path)


__all__ = ["FORWARDED_HEADERS", "ProxyWebPassthroughView", "forwarded_headers"]
