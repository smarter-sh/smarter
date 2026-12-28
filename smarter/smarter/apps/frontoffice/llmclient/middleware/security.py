"""
The middleware that rejects requests for hosts that Smarter doesn't serve.

:class:`SmarterSecurityMiddleware` replaces Django's ``SecurityMiddleware`` in ``settings.MIDDLEWARE``. Django's
``ALLOWED_HOSTS`` accepts every host under the platform's API domain and under each verified custom domain, whether or
not a resource serves it. This middleware then accepts only the hosts of actual resources: the LLMClients, and the
Proxies with custom domains.
"""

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

from ..models import LLMClient, get_cached_llmclient_by_request

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])
logger.debug(
    "is %s",
    SmarterHelperMixin().formatted_state_ready,
)


class SmarterSecurityMiddleware(DjangoSecurityMiddleware, SmarterHelperMixin):
    """
    Reject requests for unknown hosts with a ``400`` response, and add Django's security headers to responses.

    It subclasses Django's ``SecurityMiddleware``, whose ``process_response()`` adds the headers.
    :meth:`process_request` replaces Django's, so ``SECURE_SSL_REDIRECT`` has no effect: in AWS, Traefik redirects HTTP
    to HTTPS.

    **Which requests are allowed**

    While the ``enable_middleware_security`` waffle switch is active, a request is allowed if any of these is true:

    1. its path is a health check, ``favicon.ico``, ``robots.txt`` or ``sitemap.xml``;
    2. its host begins with one of ``smarter_settings.platform_internal_ip_prefixes``, as in a load balancer's health
       check;
    3. its host is a local host, e.g. ``localhost``;
    4. it is an ACME challenge, with which a certificate authority verifies a domain;
    5. its host matches one of ``smarter_settings.allowed_hosts``;
    6. its host is a Proxy's custom host, or that of an LLMClient (:meth:`is_resource_host`).

    **What happens to the others**

    Most of them come from scanners that look for vulnerable software. :meth:`reject` counts them, and answers a client
    that sends too many with ``429`` or ``403`` instead of ``400``.

    The middleware logs URLs with :func:`~smarter.common.utils.mask_url_query`, because the query string can contain the
    session key of a chat.
    """

    def __init__(self, get_response: GetResponseCallable | AsyncGetResponseCallable):
        """
        Create the middleware, and the two throttles that count the requests that it rejects.

        :class:`~smarter.lib.django.middleware.sensitive_files.SmarterBlockSensitiveFilesMiddleware` and
        :class:`~smarter.lib.django.middleware.excessive_404.SmarterBlockExcessive404Middleware` come later in
        ``settings.MIDDLEWARE``, so they never receive a request that this middleware rejects.

        :param get_response: The next middleware, or the view.
        """
        super().__init__(get_response)
        # the sensitive-files middleware's throttle, which comes after this middleware, also counts
        # the probes that this one rejects: see process_request.
        self.probe_throttle = SmarterBlockSensitiveFilesMiddleware(get_response)
        # and the excessive-404 middleware's, in a counter of its own: see reject.
        self.rejected_host_throttle = SmarterBlockExcessive404Middleware(get_response)

    def __call__(self, request):
        """
        Handle a synchronous request, and pass on a health check or the like without any processing.

        :param request: The request.
        :returns: The response, or the coroutine of :meth:`__acall__` if the middleware is asynchronous.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return self.get_response(request)

        logger.debug("Request received: %s %s", request.method, request.path)
        return super().__call__(request)

    async def __acall__(self, request):
        """
        Handle an asynchronous request, for which :meth:`__call__` calls it.

        :param request: The request.
        :returns: The response.
        """
        logger.debug("Request received: %s %s", request.method, request.path)
        return await super().__acall__(request)

    @property
    def formatted_class_name(self) -> str:
        """
        Return the dotted name of the class and the instance's id, formatted for log messages.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def is_resource_host(self, request: HttpRequest, host: str, masked_url: str) -> bool:
        """
        Return whether the request's host belongs to a resource: a Proxy's custom host, or the host of an LLMClient.

        :class:`~smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware`, which precedes this
        middleware, has already resolved a Proxy's custom host.
        :func:`~smarter.apps.frontoffice.llmclient.models.get_cached_llmclient_by_request` resolves an LLMClient's.

        :param request: The request.
        :param host: The request's host.
        :param masked_url: The request's URL, with its query string masked, for the log.
        :returns: True if a Proxy or an LLMClient serves the host.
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
        Allow the request, or reject it if its host is not one that Smarter serves.

        The class's docstring lists the conditions. While the ``enable_middleware_security`` waffle switch is inactive,
        every request is allowed.

        :param request: The request.
        :returns: None to allow the request, the response of :meth:`reject` for an unknown host, or a ``500`` response
            if the request has no host.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SECURITY):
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
        Return whether a host is one of local development, e.g. ``localhost:9357`` or ``example.api.localhost``.

        Only the last label of the host, without the port, is compared with those of ``SmarterValidator.LOCAL_HOSTS``.
        This also matches any IP address that ends in ``.1``, as ``127.0.0.1`` does.

        :param host: The request's host, with or without a port.
        :returns: True if the last label matches, or if the host is in ``SmarterValidator.LOCAL_HOSTS``.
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
        Return whether a host matches one of ``smarter_settings.allowed_hosts``.

        :param host: The request's host.
        :returns: True if it matches one of the shell-style patterns, e.g. ``*.example.com``.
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
        Return the response to a request for a host that Smarter doesn't serve, and count the request.

        Scanners send hundreds of these requests at a time, e.g. for ``/wp-json/`` or ``/.env`` on an LLMClient's host.
        A request for a sensitive path is counted with those on the platform's own hosts, and a client that exceeds the
        limit receives ``429``. Every request is also counted by
        :class:`~smarter.lib.django.middleware.excessive_404.SmarterBlockExcessive404Middleware`, regardless of its
        path, and a client that exceeds that limit receives ``403`` for unknown hosts.

        :param request: The request.
        :param masked_url: The request's URL, with its query string masked, for the log.
        :returns: The ``429`` or ``403`` response for a client that has exceeded a limit, otherwise a ``400`` response.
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
