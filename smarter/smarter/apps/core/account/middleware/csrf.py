"""
CSRF protection that also accepts requests from the domains of deployed LLMClients.

Django rejects an unsafe request, such as a ``POST``, whose origin isn't in ``settings.CSRF_TRUSTED_ORIGINS``. An
LLMClient can be deployed to a domain of its own, and users create these at any time, so the list can't contain all of
them. :class:`SmarterCsrfViewMiddleware` therefore replaces Django's
:class:`~django.middleware.csrf.CsrfViewMiddleware`, and determines the trusted origins of each request separately.

**How it works**

For a ``POST`` to an LLMClient at ``https://support.example.com``, :meth:`SmarterCsrfViewMiddleware.process_view` does
the following:

1. It applies the rules that skip the check altogether, which are listed below. None applies.
2. It classifies the request as one for an LLMClient (:meth:`SmarterCsrfViewMiddleware.llmclient_request_kind`).
3. It adds ``https://support.example.com`` to the settings' origins
   (:meth:`SmarterCsrfViewMiddleware.get_dynamic_trusted_origins`).
4. It lets Django check the token and the origin against that list. If Django rejects the request, the path, origin and
   client are logged at ERROR.

**Requests that skip the check**

- Amnesty paths, such as health checks, and hosts that start with an internal IP prefix of the platform.
- Every request in the local environment.
- Every request while the ``ENABLE_MIDDLEWARE_CSRF`` waffle switch is off.
- Requests to an LLMClient while the ``CSRF_SUPPRESS_FOR_LLM_CLIENTS`` waffle switch is on.

**Rules**

- ``settings.CSRF_TRUSTED_ORIGINS`` is never changed. Each request gets a new list.
- One middleware instance serves all requests, so what is learned about a request is stored on the request. The
  exception is the origin lists that Django's code reads from the instance: they are replaced during Django's check and
  restored immediately afterwards.

The middleware also renews the CSRF cookie of signed-in users, so that it doesn't expire before their session: see
:meth:`SmarterCsrfViewMiddleware.renews_csrf_cookie`.
"""

from collections import defaultdict
from urllib.parse import urlparse

from django.conf import settings
from django.http import HttpRequest, HttpResponseForbidden
from django.http.response import HttpResponseBase
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils.functional import cached_property

from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.mixins.helper_mixin import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django import waffle

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])

CSRF_SAFE_METHODS = frozenset(("GET", "HEAD", "OPTIONS", "TRACE"))
"""The HTTP methods that Django never checks, because they must not change any data."""

LLMCLIENT_REQUEST_KIND_ATTRIBUTE = "_smarter_csrf_llmclient_request_kind"
"""The request attribute that caches the result of :meth:`SmarterCsrfViewMiddleware.llmclient_request_kind`."""


if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_CSRF):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class SmarterCsrfViewMiddleware(CsrfViewMiddleware, SmarterRequestMixin):
    """
    Django's CSRF middleware, extended to trust the domain of the LLMClient that a request is addressed to.

    ``settings.MIDDLEWARE`` includes it in place of Django's ``CsrfViewMiddleware``. It differs in three ways:

    - It adds an LLMClient's own origin to the trusted origins of the request, because LLMClients are deployed to
      domains that ``settings.CSRF_TRUSTED_ORIGINS`` doesn't list.
    - It skips the check for some requests, such as health checks and everything in the local environment. The module's
      documentation lists them all.
    - It renews the CSRF cookie on the pages of signed-in users.

    One instance serves all requests. It inherits from :class:`SmarterRequestMixin` for its helper methods, but doesn't
    use its own request state: a request is classified with a separate mixin instance. A request that can't be
    classified receives the full check.

    Start with :meth:`process_view`, which decides whether a request is accepted, and :meth:`process_response`, which
    renews the cookie.
    """

    def __init__(self, get_response):
        """
        Initialize Django's CSRF middleware and the instance's :class:`SmarterRequestMixin`.

        :param get_response: The next handler in the middleware chain.
        """
        super().__init__(get_response)

        # initialize request mixin WITHOUT fake users/admin state
        SmarterRequestMixin.__init__(self)

    def __call__(self, request):
        """
        Process a request, skipping the CSRF middleware for an amnesty path.

        An amnesty path, e.g. a health check, goes straight to the next handler. For any other request, Django's own
        ``__call__`` runs :meth:`process_response`, and Django calls :meth:`process_view` before the view.

        :param request: The incoming request.
        :returns: The response.
        """
        if self.deserves_amnesty(request.path):
            return self.get_response(request)
        return super().__call__(request)

    @cached_property
    def formatted_class_name(self) -> str:
        """
        Return the class name and the instance id, formatted for log messages.

        It identifies the instance, not a request.
        """
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def get_dynamic_trusted_origins(
        self,
        request: HttpRequest,
    ) -> list[str]:
        """
        Return the trusted origins of a request: those of the settings, and the request's own if it is for an LLMClient.

        A request for an LLMClient or a configuration api adds its own origin, e.g. ``https://example.com``. If the
        origin can't be determined, the error is logged and only the settings' origins are returned. The settings are
        never changed.

        :param request: The request.
        :returns: A new list of trusted origins.
        """

        origins = list(settings.CSRF_TRUSTED_ORIGINS)

        try:
            is_llmclient, is_config = self.llmclient_request_kind(request)
            if is_llmclient or is_config:
                origin = request.build_absolute_uri("/").rstrip("/")

                if origin not in origins:
                    origins.append(origin)
        # pylint: disable=broad-except
        except Exception as exc:
            logger.exception(
                "failed building dynamic CSRF origins: %s",
                exc,
            )

        return origins

    def llmclient_request_kind(self, request: HttpRequest) -> tuple[bool, bool]:
        """
        Return whether a request is for an LLMClient, and whether it is for a configuration api.

        One middleware instance serves all requests, so each request is classified with a :class:`SmarterRequestMixin`
        of its own, and the result is stored on the request. A request that can't be classified is neither, so it
        receives the full CSRF check.

        :param request: The request.
        :returns: ``(is_llmclient, is_config)``.
        """
        kind = getattr(request, LLMCLIENT_REQUEST_KIND_ATTRIBUTE, None)
        if kind is None:
            try:
                srm = SmarterRequestMixin(request)
                kind = (bool(srm.is_llmclient), bool(srm.is_config))
            # pylint: disable=broad-except
            except Exception as exc:
                logger.warning(
                    "could not classify %s: %s",
                    request.path,
                    exc,
                )
                kind = (False, False)
            setattr(request, LLMCLIENT_REQUEST_KIND_ATTRIBUTE, kind)
        return kind

    @cached_property
    def csrf_trusted_origins_hosts(self) -> list[str]:
        """
        Return the hosts of ``CSRF_TRUSTED_ORIGINS``, without a leading wildcard, as Django's code expects them.

        While Django checks a request, :meth:`process_view` replaces the value with the hosts of that request's own
        list.

        :returns: The trusted hosts, e.g. ``.example.com`` for ``https://*.example.com``.
        """
        return [urlparse(origin).netloc.lstrip("*") for origin in settings.CSRF_TRUSTED_ORIGINS]

    @cached_property
    def allowed_origins_exact(self) -> set[str]:
        """
        Return the origins of ``CSRF_TRUSTED_ORIGINS`` that have no wildcard, and must therefore match exactly.

        :returns: The set of exact origins.
        """
        return {origin for origin in settings.CSRF_TRUSTED_ORIGINS if "*" not in origin}

    @cached_property
    def allowed_origin_subdomains(self) -> defaultdict[str, list[str]]:
        """
        Return the domains of ``CSRF_TRUSTED_ORIGINS`` whose subdomains are all trusted, by scheme.

        :returns: A dict of scheme to the list of trusted parent domains.
        """
        allowed_origin_subdomains = defaultdict(list)

        for origin in settings.CSRF_TRUSTED_ORIGINS:
            if "*" not in origin:
                continue
            parsed = urlparse(origin)
            domain = parsed.netloc.lstrip("*")
            allowed_origin_subdomains[parsed.scheme].append(domain)

        return allowed_origin_subdomains

    def renews_csrf_cookie(self, request: HttpRequest, response: HttpResponseBase) -> bool:
        """
        Return whether a response should renew the CSRF cookie: a page of the web console, for a signed-in user.

        The CSRF cookie lasts for ``CSRF_COOKIE_AGE`` (1 day), but the session for ``SESSION_COOKIE_AGE`` (28 days).
        Django sets the cookie only if the request used the token, e.g. with ``{% csrf_token %}``, and the pages that
        host the React apps don't. Without the renewal, every app that writes with ``fetchDjangoUrl()`` would fail with
        a 403, "CSRF cookie not set", from the second day of a session.

        :param request: The request.
        :param response: The view's response.
        :returns: True for a successful HTML response to a ``GET`` of a signed-in user, so that the cookie lasts as long
            as they keep using the console. It is False for api responses, redirects, errors and anonymous visitors.
        """
        if request.method != "GET" or response.status_code != 200:
            return False
        if not response.get("Content-Type", "").startswith("text/html"):
            return False
        user = getattr(request, "user", None)
        return bool(user is not None and user.is_authenticated)

    def process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Renew the CSRF cookie on the console pages of a signed-in user, and then let Django set it.

        ``get_token()`` returns the request's current token, or creates one if the cookie has expired, and marks the
        cookie for update. Django's ``process_response()`` then sends it with a new ``CSRF_COOKIE_AGE``.

        :param request: The request.
        :param response: The view's response.
        :returns: The response, with the ``csrftoken`` cookie if it was renewed.
        """
        if self.renews_csrf_cookie(request, response):
            get_token(request)
        return super().process_response(request, response)

    def process_view(
        self,
        request: HttpRequest,
        callback,
        callback_args,
        callback_kwargs,
    ):
        """
        Check the CSRF token and origin of a request, unless one of the rules that skip the check applies.

        The check is skipped for amnesty paths, while the ``ENABLE_MIDDLEWARE_CSRF`` switch is off, in the local
        environment, for health checks and internal hosts, and for LLMClients while ``CSRF_SUPPRESS_FOR_LLM_CLIENTS`` is
        on. Django checks any other request, against the trusted origins of :meth:`get_dynamic_trusted_origins`. A
        rejected request is logged at ERROR.

        The method never calls ``self.get_response(request)``. It returns None, and Django then calls the view.

        :param request: The request.
        :param callback: The view function.
        :param callback_args: The view's positional arguments.
        :param callback_kwargs: The view's keyword arguments.
        :returns: None if the request is accepted, or Django's ``403`` response.
        """

        if self._bypasses_csrf_check(request):
            return None

        if request.method in CSRF_SAFE_METHODS:
            # Django never checks the origin of a safe request, so it needs no classification.
            return super().process_view(request, callback, callback_args, callback_kwargs)

        #
        # LLMClient bypass
        #
        is_llmclient, _ = self.llmclient_request_kind(request)
        if is_llmclient and waffle.switch_is_active(waffle.SmarterWaffleSwitches.CSRF_SUPPRESS_FOR_LLM_CLIENTS):
            logger.info(
                "llmclient CSRF bypass: %s",
                request.path,
            )
            return None

        response = self._process_view_with_dynamic_origins(request, callback, callback_args, callback_kwargs)

        if isinstance(response, HttpResponseForbidden):
            self._log_csrf_failure(request)

        return response

    def _bypasses_csrf_check(self, request: HttpRequest) -> bool:
        """
        Return whether a request skips the CSRF check regardless of its method.

        The rules are, in order: an amnesty path, the ``ENABLE_MIDDLEWARE_CSRF`` switch being off, the local
        environment, a health check path in ``amnesty_urls``, and a host that starts with one of the platform's internal
        IP prefixes.

        :param request: The request.
        :returns: True if one of these bypass rules applies.
        """
        if self.deserves_amnesty(request.path):
            return True

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_CSRF):
            return True

        if smarter_settings.environment == SmarterEnvironments.LOCAL:
            return True

        path = request.path.strip("/")

        if path in getattr(self, "amnesty_urls", []):
            # health check bypass
            return True

        host = request.get_host()

        if host.startswith(tuple(smarter_settings.platform_internal_ip_prefixes)):
            # internal IP bypass
            return True

        return False

    def _process_view_with_dynamic_origins(
        self,
        request: HttpRequest,
        callback,
        callback_args,
        callback_kwargs,
    ):
        """
        Run Django's CSRF check with the request's own list of trusted origins.

        Django's code reads the trusted origins from the middleware instance. This method replaces them with those of
        :meth:`get_dynamic_trusted_origins`, calls Django's ``process_view()``, and restores the originals, even if the
        check raises an exception.

        :param request: The request.
        :param callback: The view function.
        :param callback_args: The view's positional arguments.
        :param callback_kwargs: The view's keyword arguments.
        :returns: None to let the request through, or Django's ``403`` response.
        """
        dynamic_origins = self.get_dynamic_trusted_origins(request)

        original_exact = self.allowed_origins_exact
        original_subdomains = self.allowed_origin_subdomains
        original_hosts = self.csrf_trusted_origins_hosts

        try:
            self.csrf_trusted_origins_hosts = [urlparse(origin).netloc.lstrip("*") for origin in dynamic_origins]
            self.allowed_origins_exact = {origin for origin in dynamic_origins if "*" not in origin}
            allowed_subdomains = defaultdict(list)
            for origin in dynamic_origins:
                if "*" not in origin:
                    continue
                parsed = urlparse(origin)
                domain = parsed.netloc.lstrip("*")
                allowed_subdomains[parsed.scheme].append(domain)

            self.allowed_origin_subdomains = allowed_subdomains
            response = super().process_view(request, callback, callback_args, callback_kwargs)

        finally:
            self.allowed_origins_exact = original_exact
            self.allowed_origin_subdomains = original_subdomains
            self.csrf_trusted_origins_hosts = original_hosts

        return response

    def _log_csrf_failure(self, request: HttpRequest) -> None:
        """
        Log a request that failed the CSRF check, at ERROR, with its path, origin and client.

        :param request: The rejected request.
        """
        logger.error(
            (
                "CSRF validation failed "
                "| path=%s "
                "| method=%s "
                "| origin=%s "
                "| referer=%s "
                "| remote_addr=%s "
                "| user_agent=%s"
            ),
            request.path,
            request.method,
            request.META.get("HTTP_ORIGIN"),
            request.META.get("HTTP_REFERER"),
            request.META.get("REMOTE_ADDR"),
            request.META.get("HTTP_USER_AGENT"),
        )
