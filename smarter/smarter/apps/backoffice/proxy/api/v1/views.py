# pylint: disable=W0613
"""
Proxy api/v1/proxy views: the Proxy passthrough.

- ``GET proxy/``: the Proxies that the caller may use.
- ``<METHOD> proxy/<name>/<path>``: forward the request to the Proxy's provider, at
  ``<baseUrl><path>``, with the provider's API key, and return the provider's response.
- ``<METHOD> https://<name>.<domain>/<path>``: the same, on the custom host of a Proxy whose custom domain is
  verified. See :mod:`smarter.apps.backoffice.proxy.api.v1.custom_host_urls`.

The caller authenticates with a Smarter API key, in any of the headers that LLM SDKs use. See
:mod:`smarter.apps.backoffice.proxy.authentication`.
"""

from typing import Optional

from django.http import JsonResponse
from django.http.response import HttpResponseBase
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView

from smarter.apps.backoffice.proxy.authentication import SmarterProxyAuthentication
from smarter.apps.backoffice.proxy.contract.models import ProxyApiProxies, ProxyApiProxy
from smarter.apps.backoffice.proxy.exceptions import ProxyError, ProxyNotFoundError
from smarter.apps.backoffice.proxy.middleware import proxy_id_of
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.services import (
    ProxyForwarder,
    proxies_for,
    resolve_proxy,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])


class ProxyApiViewBase(APIView):
    """
    Base class of the Proxy passthrough's views.

    Only a Smarter API key authenticates: the web console's session does not, so that the
    passthrough is not exposed to cross-site requests.
    """

    authentication_classes = [SmarterProxyAuthentication]
    permission_classes = [IsAuthenticated]

    def get_user_profile(self, request: Request) -> UserProfile:
        """
        Return the profile that the request acts as: the Smarter API key's own, from the cache.

        A user can belong to several accounts, with a profile in each, and a key is issued in one of
        them. The request acts as that profile, so that the Proxy is resolved from the key's account,
        and the request is charged and journaled to it, whatever the user's newest profile is.

        :param request: The authenticated request.
        :returns: The key's UserProfile, or the user's own when no key authenticated the request.
        """
        api_key = self.get_smarter_api_key(request)
        if api_key is None:
            return UserProfile.get_cached_object(user=request.user)  # type: ignore[arg-type]
        user_profile = UserProfile.get_cached_object(pk=api_key.user_profile_id)  # type: ignore[attr-defined]
        return user_profile

    def get_smarter_api_key(self, request: Request) -> Optional[SmarterAuthToken]:
        """
        Return the Smarter API key that authenticated the request.

        :param request: The authenticated request.
        :returns: The key, or None if the request was authenticated otherwise.
        """
        api_key = request.auth
        if isinstance(api_key, SmarterAuthToken):
            return api_key
        return None


class ProxyListView(ProxyApiViewBase):
    """The Proxies that the caller may use, with their URLs."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the Proxies that the caller may use, ordered by name.

        :param request: The authenticated request.
        :returns: A :class:`ProxyApiProxies` document, as JSON.
        """
        user_profile = self.get_user_profile(request)
        usable_proxies = list(proxies_for(user_profile).order_by("name"))
        api_key = self.get_smarter_api_key(request)
        if api_key is not None and api_key.is_scoped:
            usable_proxies = [proxy for proxy in usable_proxies if api_key.allows(proxy.record_locator)]
        proxies = [ProxyApiProxy.from_model(proxy, request) for proxy in usable_proxies]
        return JsonResponse(ProxyApiProxies(proxies=proxies).model_dump(mode="json"))


class ProxyPassthroughView(ProxyApiViewBase):
    """
    Forward a request to a Proxy's provider, and return its response, as it is.

    Errors of Smarter's own, e.g. an unknown Proxy, are JSON, in the shape that the OpenAI and
    Anthropic SDKs report: ``{"error": {"message": ..., "type": "smarter_proxy_error", "code": ...}}``.
    """

    # HEAD is handled by get(), as Django does for every view.
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    def get_proxy(self, request: Request, name: str, user_profile: UserProfile) -> Proxy:
        """
        The Proxy that the request is for: the one named in the url, of those that the caller may use.

        :param request: The authenticated request.
        :param name: The Proxy's name, from the url.
        :param user_profile: The caller's profile.
        :returns: The Proxy.
        :raises ProxyNotFoundError: If the caller may use no Proxy of that name.
        """
        proxy = resolve_proxy(name, user_profile)
        return proxy

    def check_scope(self, request: Request, proxy: Proxy) -> None:
        """
        Refuse a Smarter API key that is scoped to another resource than the Proxy.

        :param request: The authenticated request.
        :param proxy: The Proxy that the request is for.
        :raises ProxyNotFoundError: If the key may not call the Proxy, as if the Proxy were not shared with
            the caller, so that a scoped key reveals nothing of the other Proxies.
        """
        api_key = self.get_smarter_api_key(request)
        if api_key is None:
            return
        if api_key.allows(proxy.record_locator):
            return
        raise ProxyNotFoundError(f"Proxy {proxy.name} does not exist, or is not shared with you.")

    def passthrough(self, request: Request, name: str, path: str = "") -> HttpResponseBase:
        """
        Forward the request to the named Proxy's provider, and return the provider's response.

        :param request: The authenticated request, whose method, query string, headers and body are
            forwarded.
        :param name: The Proxy's name, from the url.
        :param path: The provider API path after the Proxy's name, from the url.
        :returns: The provider's response, or a JSON error response when the Proxy cannot be resolved
            or the forward fails with a :class:`ProxyError`.
        """
        try:
            user_profile = self.get_user_profile(request)
            proxy = self.get_proxy(request, name, user_profile)
            self.check_scope(request, proxy)
            api_key = self.get_smarter_api_key(request)
            return ProxyForwarder(proxy, user_profile, api_key).forward(
                method=request.method or "GET",
                path=path,
                query_string=request.META.get("QUERY_STRING", ""),
                headers=request.headers,
                body=request.body,
            )
        except ProxyError as e:
            return JsonResponse(e.to_dict(), status=e.status)

    def get(self, request: Request, name: str, path: str = "", *args, **kwargs):
        """
        Forward a GET request: see :meth:`passthrough`.

        :param request: The request.
        :param name: The Proxy's name.
        :param path: The provider API path.
        :returns: The provider's response.
        """
        return self.passthrough(request, name, path)

    def post(self, request: Request, name: str, path: str = "", *args, **kwargs):
        """
        Forward a POST request: see :meth:`passthrough`.

        :param request: The request.
        :param name: The Proxy's name.
        :param path: The provider API path.
        :returns: The provider's response.
        """
        return self.passthrough(request, name, path)

    def put(self, request: Request, name: str, path: str = "", *args, **kwargs):
        """
        Forward a PUT request: see :meth:`passthrough`.

        :param request: The request.
        :param name: The Proxy's name.
        :param path: The provider API path.
        :returns: The provider's response.
        """
        return self.passthrough(request, name, path)

    def patch(self, request: Request, name: str, path: str = "", *args, **kwargs):
        """
        Forward a PATCH request: see :meth:`passthrough`.

        :param request: The request.
        :param name: The Proxy's name.
        :param path: The provider API path.
        :returns: The provider's response.
        """
        return self.passthrough(request, name, path)

    def delete(self, request: Request, name: str, path: str = "", *args, **kwargs):
        """
        Forward a DELETE request: see :meth:`passthrough`.

        :param request: The request.
        :param name: The Proxy's name.
        :param path: The provider API path.
        :returns: The provider's response.
        """
        return self.passthrough(request, name, path)


class ProxyCustomHostPassthroughView(ProxyPassthroughView):
    """
    A Proxy's passthrough on its custom host, ``https://<name>.<domain>/<path>``.

    The host names the Proxy: :class:`~smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware`
    found it, and the url has no name. The caller must still be allowed to use it, as on
    ``/api/v1/proxy/<name>/``.
    """

    def get_proxy(self, request: Request, name: str, user_profile: UserProfile) -> Proxy:
        """
        The Proxy whose custom host the request is for, if the caller may use it.

        :param request: The authenticated request, for a Proxy's custom host.
        :param name: Unused: the url has no name.
        :param user_profile: The caller's profile.
        :returns: The Proxy.
        :raises ProxyNotFoundError: If the request is not for a Proxy's custom host, or the caller may not use it.
        """
        proxy_id = proxy_id_of(request)  # type: ignore[arg-type]
        proxy = None
        if proxy_id is not None:
            usable_proxies = proxies_for(user_profile).select_related(
                "provider__api_key",
                "api_key_secret",
                "user_profile__user",
                "user_profile__account",
            )
            proxy = usable_proxies.filter(pk=proxy_id).first()
        if proxy is None:
            host = request.get_host()
            raise ProxyNotFoundError(f"No Proxy at {host} is shared with you.")
        return proxy


__all__ = ["ProxyCustomHostPassthroughView", "ProxyListView", "ProxyPassthroughView"]
