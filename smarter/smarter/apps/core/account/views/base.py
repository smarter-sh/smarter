"""
The base classes of the views that know who is asking: the web console's signed-in pages, and the apis that a.

deployed LLMClient serves.

They mix in :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, which resolves the request's user, user
profile and account, so they belong to the account app. The views that don't need to know who is asking, e.g.
:class:`~smarter.lib.django.views.SmarterWebHtmlView`, are framework code, in :mod:`smarter.lib.django.views`.
"""

from http import HTTPStatus
from typing import Optional

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.http.response import HttpResponseBase
from django.utils.cache import patch_vary_headers
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control, cache_page, never_cache

from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.throttling import throttle_wait
from smarter.lib.django.views import (
    SmarterView,
    SmarterWebHtmlView,
    redirect_and_expire_cache,
)


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Check if logging should be done based on the waffle switch.

    :param level: The log level of the message. It is ignored: the switch turns every level on or off.
    :returns: True if the ``VIEW_LOGGING`` waffle switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.VIEW_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


@method_decorator(login_required, name="dispatch")
class SmarterAuthenticatedWebView(SmarterWebHtmlView, SmarterRequestMixin):
    """
    An optimized view that requires authentication.

    Only authenticated users can access any HTTP method (GET, POST, etc.) on this view. Its ``dispatch``
    method checks ``request.user.is_authenticated`` explicitly, and redirects an anonymous user to the
    login page with a response that expires the cache, so that sensitive data is not stored or leaked.
    The class is also decorated with ``@login_required``, but the explicit check in ``dispatch`` is what
    redirects, rather than raising, for an unauthenticated user.

    By inheriting from both Django's ``View`` and the custom ``SmarterRequestMixin``, it
    ensures consistent request handling and integration with Smarter-specific request features.

    The view also includes helpers for retrieving the account and user profile associated with the request,
    and will force a 404 response for users who do not have a valid profile, ensuring that only properly
    provisioned users can access protected resources.

    By enforcing authentication at the dispatch level, this view provides a robust foundation for building
    secure, user-specific pages in the Smarter platform.

    Successful responses vary on the ``Cookie`` header.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        SmarterRequestMixin.__init__(self, **kwargs)

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterAuthenticatedWebView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def log_ready_status(self) -> None:
        """
        Log the ready status of the view at DEBUG, building the message only when it will be logged.

        :returns: None.
        """
        if logger.should_log(logging.DEBUG):
            logger.debug("is %s", self.ready_state)

    def setup(self, request: HttpRequest, *args, **kwargs) -> None:
        """
        Set up the view with the request and any additional arguments.

        This method initializes the SmarterRequestMixin with the request, and marks the request as
        not an internal api request.

        :param request: The HTTP request object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        """
        user = getattr(request, "user", None)
        # This flag is used to circumvent DRF token authentication for the brokered
        # request we make to our own API views in get_brokered_json_response().
        # We initialize it now, to ensure that it's present for any downstream
        # code that might check it before we get to dispatch().
        request = self.set_is_internal_api_request(request, False)
        super().setup(request, *args, **kwargs)
        if isinstance(user, AnonymousUser):
            user = None
        SmarterRequestMixin.smarter_request_setup(self, *args, request=request, user=user, **kwargs)
        if super().ready:
            self._ready = True
        self.log_ready_status()

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Dispatch the request, redirecting to login if the user is anonymous.

        :param request: The HTTP request object.
        :param args: Passed to the view.
        :param kwargs: Passed to the view.
        :returns: The view's response, which varies on ``Cookie``, or a redirect to ``/login/`` that
            expires the cache.
        """
        if hasattr(request, "user") and hasattr(request.user, "is_authenticated") and request.user.is_authenticated:
            response = super().dispatch(request, *args, **kwargs)
            patch_vary_headers(response, ["Cookie"])
            if not self.smarter_request:
                self.smarter_request = request
            return response

        return redirect_and_expire_cache(path="/login/")


@method_decorator(cache_control(max_age=smarter_settings.subsystem_cache_expiration), name="dispatch")
@method_decorator(cache_page(smarter_settings.subsystem_cache_expiration), name="dispatch")
class SmarterAuthenticatedCachedWebView(SmarterAuthenticatedWebView):
    """
    An optimized and cached web view that requires authentication.

    This class uses two important Django decorators, both applied via ``method_decorator`` to the ``dispatch`` method:

    1. **@cache_control**: Sets HTTP cache headers on responses from this view, specifying the maximum age for cached content.
       This instructs browsers and proxies to cache the response for a defined period, improving performance for repeat visits.

    2. **@cache_page**: Enables full-page caching at the Django view level, storing rendered responses in the cache backend.
       This dramatically reduces server load and speeds up response times for authenticated users accessing the same content.

    Both decorators work together to ensure that authenticated users receive cached content when appropriate, while still
    enforcing authentication via the parent class (:class:`SmarterAuthenticatedWebView`).

    This view is ideal for pages where content is user-specific but does not change frequently, allowing for efficient caching
    without compromising security. The dispatch method also patches vary headers to ensure proper cache differentiation based
    on cookies, further protecting user data.
    """

    def log_ready_status(self) -> None:
        """
        Log the ready status of the view at INFO, building the message only when it will be logged.

        :returns: None.
        """
        if logger.should_log(logging.INFO):
            logger.info("is %s", self.ready_state)

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Dispatch the request and patch vary headers for successful responses.

        :param request: The HTTP request object.
        :param args: Passed to the view.
        :param kwargs: Passed to the view.
        :returns: The view's response, which varies on ``Cookie`` if its status is below 300.
        """
        response = super().dispatch(request, *args, **kwargs)
        if response.status_code > 299:
            return response
        patch_vary_headers(response, ["Cookie"])
        return response


@method_decorator(never_cache, name="dispatch")
class SmarterAuthenticatedNeverCachedWebView(SmarterAuthenticatedWebView):
    """
    An optimized web view that requires authentication and is never cached.

    It combines two behaviors:

    1. **Authentication** (inherited from :class:`SmarterAuthenticatedWebView`): Ensures that only authenticated users can access any HTTP method (GET, POST, etc.) on this view. If an unauthenticated user attempts access, they are redirected to the login page and the cache is expired to prevent sensitive data leakage.

    2. **@never_cache**, applied via ``method_decorator`` to the ``dispatch`` method: Explicitly instructs browsers, proxies, and Django itself to never cache responses from this view. This is critical for views that display user-specific or sensitive information, ensuring that no part of the response is stored or reused.

    Together, they guarantee that:

    - Only logged-in users can access the view.
    - Every response is generated fresh for each request, with no caching at any layer.

    This makes it ideal for pages displaying private, frequently changing, or security-sensitive data, where both authentication and cache prevention are essential.
    """


class SmarterAdminWebView(SmarterAuthenticatedNeverCachedWebView):
    """
    An admin-only optimized web view that is never cached.

    Its ``dispatch`` method checks the user explicitly, rather than with a decorator such as
    ``@staff_member_required``, so that a user who may not access the view is redirected rather than
    shown an error:

    - An anonymous user is redirected to ``/login/``.
    - An authenticated user who is not marked as staff (``is_staff``) is redirected to the admin login page.

    Both redirects expire the cache. In addition, this view inherits from
    :class:`SmarterAuthenticatedNeverCachedWebView`, which is never cached. This means:

    - Only authenticated staff members can access the view.
    - Every response is generated fresh for each request, with no caching at any layer.

    This combination makes the view ideal for admin pages that display sensitive or frequently changing data, ensuring
    both strict access control and cache prevention.
    """

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Redirect anonymous users to the login page and non-staff users to the admin login, then dispatch.

        The response varies on the ``Cookie`` header.

        :param request: The request.
        :param args: Passed to the view.
        :param kwargs: Passed to the view.
        :returns: The view's response, or a redirect that expires the cache.
        """
        # Enforce login_required
        user = getattr(request, "user", None)
        if not (user and getattr(user, "is_authenticated", False)):
            return redirect_and_expire_cache(path="/login/")

        # Enforce staff_member_required
        if not getattr(user, "is_staff", False):
            # Redirect to admin login page for non-staff users
            return redirect_and_expire_cache(path="/admin/login/?next=" + request.path)

        response = super().dispatch(request, *args, **kwargs)
        patch_vary_headers(response, ["Cookie"])
        return response


@method_decorator(never_cache, name="dispatch")
class SmarterOptionallyAuthenticatedApiView(SmarterView, SmarterRequestMixin):
    """
    A JSON api view whose clients may or may not be authenticated, and which is never cached.

    The web console's views, e.g. :class:`SmarterAuthenticatedWebView`, serve pages to logged-in users,
    and redirect everyone else to the login page. This view is for the apis that a deployed LLMClient
    serves to browsers and api clients that are not web console users, e.g. the configuration and
    prompt apis of a page that embeds Smarter Chat: it never redirects, and leaves authorization to the
    subclass, which knows the resource. A subclass decides, in its ``dispatch()``, whether the request
    may proceed, typically with :attr:`is_authenticated`, and answers with a JSON error if not.

    - **No login redirect.** An anonymous request reaches the subclass's ``dispatch()``.
    - **CSRF exempt.** Its clients send api keys or no credentials, not the web console's session.
    - **Never cached**, and responses vary by ``Cookie``, so that one client's data is never served to another.
    - **Rate limited**, as Django REST Framework views are, by :func:`smarter.lib.django.throttling.throttle_wait`:
      per user if authenticated, otherwise per IP address. A throttled request receives
      :meth:`throttled_response`, before the subclass's handler runs.

    It initializes :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` with the request, as
    :class:`SmarterAuthenticatedWebView` does, so the request's account, user and user profile are set
    for an authenticated request, and empty for an anonymous one.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        SmarterRequestMixin.__init__(self, **kwargs)
        self._throttle_checked: bool = False
        """Whether :meth:`throttle` has checked this request against its rate limits."""
        self._throttle_wait: Optional[int] = None
        """The seconds to wait before retrying, from the check, or None if the request isn't throttled."""

    @classmethod
    def as_view(cls, **initkwargs):
        """
        The view function, CSRF exempt.

        The exemption is set here, as Django REST Framework's ``APIView`` does, rather than with
        ``@method_decorator(csrf_exempt, name="dispatch")``, because Django copies it from the most
        derived ``dispatch()``, so a subclass that overrides ``dispatch()`` would lose it.

        :param initkwargs: The view's class attributes to override, as for ``View.as_view()``.
        :returns: The view function.
        """
        view = super().as_view(**initkwargs)
        view.csrf_exempt = True  # type: ignore[attr-defined]
        return view

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterOptionallyAuthenticatedApiView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def is_authenticated(self) -> bool:
        """
        Whether the request is authenticated, by the web console's session or by an api key.

        :returns: True for an authenticated user.
        """
        user = getattr(self.smarter_request, "user", None)
        return bool(user and getattr(user, "is_authenticated", False))

    def setup(self, request: HttpRequest, *args, **kwargs) -> None:
        """
        Set up the view with the request, and initialize SmarterRequestMixin with it.

        :param request: The HTTP request object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        """
        user = getattr(request, "user", None)
        request = self.set_is_internal_api_request(request, False)
        super().setup(request, *args, **kwargs)
        if isinstance(user, AnonymousUser):
            user = None
        SmarterRequestMixin.smarter_request_setup(self, *args, request=request, user=user, **kwargs)
        if not self.smarter_request:
            self.smarter_request = request

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Dispatch the request, authenticated or not, and vary the response by ``Cookie``.

        :param request: The HTTP request object.
        :param args: Passed to the view.
        :param kwargs: Passed to the view.
        :returns: The view's response, or :meth:`throttled_response` if the request was throttled.
        """
        response: Optional[HttpResponseBase] = self.throttle(request)
        if response is None:
            response = super().dispatch(request, *args, **kwargs)
        patch_vary_headers(response, ["Cookie"])
        return response

    def throttle(self, request: HttpRequest) -> Optional[HttpResponse]:
        """
        Check the request against its rate limits, once.

        :meth:`dispatch` calls it before the handler runs. A subclass whose ``dispatch()`` does costly
        work before it calls ``super().dispatch()``, e.g. queries or creating rows, calls it first, so
        that a throttled request does none of it. The request is counted once however often it is
        called, since every check counts against the limits.

        :param request: The HTTP request object.
        :returns: :meth:`throttled_response` if the request exceeded its rate limit, otherwise None.
        """
        if not self._throttle_checked:
            self._throttle_wait = throttle_wait(request, self)
            self._throttle_checked = True
        if self._throttle_wait is None:
            return None
        response = self.throttled_response(request, self._throttle_wait)
        patch_vary_headers(response, ["Cookie"])
        return response

    # pylint: disable=unused-argument
    def throttled_response(self, request: HttpRequest, wait: int) -> HttpResponse:
        """
        Return the response to a request that exceeded its rate limit.

        :param request: The HTTP request object.
        :param wait: The number of seconds to wait before retrying.
        :returns: HTTP 429 Too Many Requests, with a ``Retry-After`` header.
        """
        response = JsonResponse(
            {"detail": f"Request was throttled. Expected available in {wait} seconds."},
            status=HTTPStatus.TOO_MANY_REQUESTS,
        )
        response["Retry-After"] = str(wait)
        return response
