"""This module is used to suppress DisallowedHost exception and return HttpResponseBadRequest instead."""

import fnmatch
from typing import Optional
from urllib.parse import urlparse

from django.http import HttpRequest, HttpResponse
from django.middleware.security import SecurityMiddleware as DjangoSecurityMiddleware

from smarter.apps.backoffice.proxy.middleware import PROXY_ID_ATTRIBUTE
from smarter.common.conf import smarter_settings
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import mask_url_query
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.http.shortcuts import (
    SmarterHttpResponseBadRequest,
    SmarterHttpResponseServerError,
)
from smarter.lib.django.middleware.excessive_404 import (
    SmarterBlockExcessive404Middleware,
)
from smarter.lib.django.middleware.sensitive_files import (
    AsyncGetResponseCallable,
    GetResponseCallable,
    SmarterBlockSensitiveFilesMiddleware,
)
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..models import LLMClient, get_cached_llmclient_by_request

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MIDDLEWARE_LOGGING])
logger.debug(
    "is %s",
    SmarterHelperMixin().formatted_state_ready,
)


class SmarterSecurityMiddleware(DjangoSecurityMiddleware, SmarterHelperMixin):
    """
    This middleware overrides Django’s built-in ``SecurityMiddleware`` to provide custom host validation logic for the Smarter platform.

    **Key Features:**

    - **Custom Host Validation:**
      Instead of relying solely on Django’s ``ALLOWED_HOSTS``, this middleware introduces ``smarter_settings.allowed_hosts``. It checks incoming requests against both the traditional allowed hosts and a dynamic list of domains associated with deployed LLMClients.

    - **LLMClient Domain Support:**
      If the request’s host matches a domain for a deployed LLMClient, the request is allowed to pass through. This enables flexible multi-tenant deployments where each LLMClient can have its own domain.

    - **Friendly Error Handling:**
      The middleware suppresses Django’s default ``DisallowedHost`` exception. Instead, it returns a ``HttpResponseBadRequest`` (400) response, which is not logged and is more user-friendly for clients.

    - **Health Check Short-Circuiting:**
      Requests from internal IP addresses or for health/readiness endpoints are allowed to pass through without further validation. This ensures that infrastructure health checks do not get blocked by host validation.

    - **Logging:**
      Uses a custom logger that respects feature flags (waffle switches) for granular control over middleware and llmclient logging.
      Urls are logged with :func:`~smarter.common.utils.mask_url_query`, because a chat's session key can be in the query string.

    **Request Validation Steps:**

    1. **Internal IPs:**
       Requests from internal IP addresses (e.g., load balancer health checks) are allowed.

    2. **Local Hosts:**
       Requests from local hosts (e.g., ``localhost``, ``127.0.0.1``) are allowed.

    3. **Health/Readiness URLs:**
       Requests to health or readiness endpoints are allowed.

    4. **Allowed Hosts:**
       Requests matching any pattern in ``smarter_settings.allowed_hosts`` are allowed.

    5. **Resource hosts:**
       Requests for a Proxy's custom host, which
       :class:`~smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware` resolved, are allowed.

       Requests where the host matches a deployed LLMClient’s domain are allowed too.

    6. **Fallback:**
       All other requests are rejected with a ``400 Bad Request`` response. A rejected request for a
       sensitive path counts toward the throttle of
       :class:`~smarter.lib.django.middleware.sensitive_files.SmarterBlockSensitiveFilesMiddleware`,
       and a throttled client gets its ``429`` instead. Every rejected request, whatever its path, counts
       toward a throttle of
       :class:`~smarter.lib.django.middleware.excessive_404.SmarterBlockExcessive404Middleware`, after which
       the client's requests for hosts that Smarter doesn't serve get a ``403``.

    **Example Usage:**

     .. code-block:: python

         MIDDLEWARE = [
             ...
             'smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware',
             ...
         ]
    """

    def __init__(self, get_response: GetResponseCallable | AsyncGetResponseCallable):
        super().__init__(get_response)
        # the sensitive-files middleware's throttle, which comes after this middleware, also counts
        # the probes that this one rejects: see process_request.
        self.probe_throttle = SmarterBlockSensitiveFilesMiddleware(get_response)
        # and the excessive-404 middleware's, in a counter of its own: see reject.
        self.rejected_host_throttle = SmarterBlockExcessive404Middleware(get_response)

    def __call__(self, request):

        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return self.get_response(request)

        logger.debug("Request received: %s %s", request.method, request.path)
        return super().__call__(request)

    async def __acall__(self, request):
        """Async version of __call__ that is swapped in when an async request is running."""
        logger.debug("Request received: %s %s", request.method, request.path)
        return await super().__acall__(request)

    @property
    def formatted_class_name(self) -> str:
        """The module and class name, with the instance id, formatted for log messages."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def is_resource_host(self, request: HttpRequest, host: str, masked_url: str) -> bool:
        """
        Whether the request's host is a resource's own: a Proxy's custom host, or a deployed LLMClient's host.

        :class:`~smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware`, which comes before this one,
        resolved a Proxy's custom host. An LLMClient's host is resolved here.

        FIX NOTE: this is ham fisted and should be refactored. we shouldn't need to instantiate a
        LLMClientHelper object just to check if the host is a domain for a deployed LLMClient.

        :param request: The request.
        :param host: The request's host.
        :param masked_url: The request's url, with its query string masked, for the log.
        :returns: True if a Proxy or an LLMClient answers the host.
        """
        if getattr(request, PROXY_ID_ATTRIBUTE, None) is not None:
            logger.debug("%s is the custom host of a Proxy", host)
            return True
        logger.debug(
            "instantiating LLMClientHelper() for url: %s",
            masked_url,
        )
        llmclient: Optional[LLMClient] = get_cached_llmclient_by_request(request=request)
        if llmclient is not None:
            logger.info("verified %s, a url of the LLMClient %s", masked_url, llmclient.name)
            return True
        return False

    def process_request(self, request: HttpRequest):
        """
        Allow the request, or reject it with a 400 response if its host is not one Smarter serves.

        When the ``ENABLE_MIDDLEWARE_SECURITY`` switch is on, a request passes if its path is a health
        check, its host is an internal IP address or a local host, it is an ACME challenge, its host
        matches ``smarter_settings.allowed_hosts``, it is a Proxy's custom host, or it resolves to an LLMClient.

        :param request: The HTTP request.
        :returns: None to let the request continue, a 400 response for a rejected host, or a 500 response
            if the request has no host.
        """
        if not waffle.switch_is_active(SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SECURITY):
            return None

        logger.debug(
            "called for %s",
            mask_url_query(self.smarter_build_absolute_uri(request)),
        )

        # 1.) If the request is from an internal ip address, allow it to pass through
        # these typically originate from health checks from load balancers.
        # ---------------------------------------------------------------------
        # Short-circuit for health checks
        if request.path.replace("/", "") in self.amnesty_urls:
            logger.debug(
                "%s found in amnesty_urls: %s",
                mask_url_query(self.smarter_build_absolute_uri(request)),
                self.amnesty_urls,
            )
            return None

        host = request.get_host()
        if not host:
            return SmarterHttpResponseServerError(
                request=request,
                error_message="Internal error (500) - could not parse request.",
            )

        # Short-circuit for any requests born from internal IP address hosts
        # This is unlikely, but not impossible.
        if any(host.startswith(prefix) for prefix in smarter_settings.platform_internal_ip_prefixes):
            logger.debug(
                "%s identified as an internal IP address, exiting.",
                mask_url_query(self.smarter_build_absolute_uri(request)),
            )
            return None

        url = self.smarter_build_absolute_uri(request)
        # what the log may show of the url: a chat's session key in its query string is masked.
        masked_url = mask_url_query(url)

        # 2.) If the request is from a local host, allow it to pass through
        # ---------------------------------------------------------------------
        if self._is_local_host(host):
            return None

        parsed_url = urlparse(url or "")

        # 3.) readiness and liveness checks
        # ---------------------------------------------------------------------
        path_parts = list(filter(None, parsed_url.path.split("/")))
        # if the entire path is healthz or readiness then we don't need to check
        if len(path_parts) == 1 and path_parts[0] in self.amnesty_urls:
            logger.debug(
                "%s found in amnesty_urls: %s",
                host,
                path_parts,
            )
            return None

        # 4.) Acme challenge requests should be allowed through
        #    http://platform.example.com/.well-known/acme-challenge/RYdbP7-MUXbQRZI1CZj-KKySBkHwHze8z04cjyN18Bk
        #    http://stackademy-sql.3141-5926-5359.api.example.com/.well-known/acme-challenge/QrRzO7QE7y6DhV8UqhfdD4_OoQ3Yh6XLR1qbJCRGcls
        # ---------------------------------------------------------------------
        if ".well-known/acme-challenge" in str(parsed_url.path):
            logger.debug(
                "%s identified as an ACME challenge request, exiting.",
                masked_url,
            )
            return None

        # 5.) If the host is in the list of allowed hosts for
        #     our environment then allow it to pass through
        # ---------------------------------------------------------------------
        if self._is_allowed_host(host):
            return None

        # 6.) If the host is a Proxy's custom host, or a deployed LLMClient's, allow it to pass through
        # ---------------------------------------------------------------------
        if self.is_resource_host(request, host, masked_url):
            return None

        # ---------------------------------------------------------------------
        # End of the road. Reject the request with a 400 Bad Request response.
        # ---------------------------------------------------------------------
        return self.reject(request, masked_url)

    def _is_local_host(self, host: str) -> bool:
        """
        Whether a request's host is a local host, e.g. ``localhost:9357``.

        :param host: The request's host, perhaps with a port.
        :returns: True if its last label is that of one of ``SmarterValidator.LOCAL_HOSTS``, or it
            is one of them.
        """
        host_no_port = host.split(":")[0]
        base_host = host_no_port.split(".")[-1]
        if base_host in [h.rsplit(".", maxsplit=1)[-1] for h in SmarterValidator.LOCAL_HOSTS]:
            logger.debug(
                "%s base host matched in SmarterValidator.LOCAL_HOSTS: %s",
                host,
                SmarterValidator.LOCAL_HOSTS,
            )
            return True

        if host in SmarterValidator.LOCAL_HOSTS:
            logger.debug(
                "%s found in SmarterValidator.LOCAL_HOSTS: %s",
                host,
                SmarterValidator.LOCAL_HOSTS,
            )
            return True
        return False

    def _is_allowed_host(self, host: str) -> bool:
        """
        Whether a request's host matches one of ``smarter_settings.allowed_hosts``.

        :param host: The request's host.
        :returns: True if it matches one of their shell-style patterns, e.g. ``*.example.com``.
        """
        for allowed_host in smarter_settings.allowed_hosts:
            if fnmatch.fnmatch(host, allowed_host):
                logger.debug(
                    "%s matched with smarter_settings.allowed_hosts: %s",
                    host,
                    allowed_host,
                )
                return True
        return False

    def reject(self, request: HttpRequest, masked_url: str) -> HttpResponse:
        """
        Reject a request for a host that Smarter doesn't serve.

        Most are scanners probing an LLMClient's host for other paths, e.g. ``/wp-json/`` or ``/.env``,
        hundreds at a time: a sensitive path counts toward the same throttle as on the platform's own
        hosts, and a throttled client gets its ``429``. Any path counts toward the limit of requests for hosts
        that Smarter doesn't serve, after which the client gets a ``403`` for them (issue #1311).

        :param request: The request.
        :param masked_url: The request's url, with its query string masked, for the log.
        :returns: The ``429`` or the ``403`` if the client is throttled, otherwise a ``400``.
        """
        throttled = self.probe_throttle.throttle_rejected_request(request)
        if throttled is not None:
            return throttled

        blocked = self.rejected_host_throttle.throttle_rejected_request(request)
        if blocked is not None:
            return blocked

        # a rejected request is the client's error, a 4xx, which Django logs as a warning too ("Bad Request: ...").
        logger.warning("%s failed security tests.", masked_url)
        return SmarterHttpResponseBadRequest(
            request=request, error_message="SecurityMiddleware() Bad Request (400) - Invalid Hostname."
        )
