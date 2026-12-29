"""
Base classes of the views that need to know which user and account a request belongs to.

They mix in :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, which determines the request's user,
user profile and account, so a subclass can use ``self.user_profile`` and ``self.account``. They are part of the account
app for that reason. Views that don't need the user, such as :class:`~smarter.lib.django.views.SmarterWebHtmlView`, are
in :mod:`smarter.lib.django.views`.

**Which class to inherit from**

- :class:`SmarterAuthenticatedNeverCachedWebView`: the usual choice for the web console's pages and apis, whose content
  is private or changes often.
- :class:`SmarterAuthenticatedWebView`: the same, without a statement about caching.
- :class:`SmarterAuthenticatedCachedWebView`: a page that changes rarely and is costly to render.
- :class:`SmarterAdminWebView`: a page for staff only.
- :class:`SmarterOptionallyAuthenticatedApiView`: an api that a deployed LLMClient serves to the public, whose clients
  may be anonymous.

The first four redirect an anonymous visitor to the login page. The last one never redirects.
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
    Return whether this module's messages are logged, according to the ``VIEW_LOGGING`` waffle switch.

    :param level: The log level of the message. It is ignored, because the switch applies to every level.
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.VIEW_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


@method_decorator(login_required, name="dispatch")
class SmarterAuthenticatedWebView(SmarterWebHtmlView, SmarterRequestMixin):
    """
    The base class of web console views that require a signed-in user.

    An anonymous visitor is redirected to the login page, whatever the HTTP method. ``@login_required`` decorates
    :meth:`dispatch` for this purpose, and the method repeats the check as a safeguard.

    For a signed-in user, :meth:`setup` prepares :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`,
    so the subclass can use the request's ``user_profile`` and ``account``. A user without a profile isn't rejected, so
    a view that needs one must check it.

    Every response varies on the ``Cookie`` header, so that a cache never returns one user's page to another. For
    content that must not be cached at all, use :class:`SmarterAuthenticatedNeverCachedWebView`.
    """

    def __init__(self, **kwargs):
        """
        Initialize both base classes.

        The user isn't known until :meth:`setup`, because the view has no request yet.

        :param kwargs: The keyword arguments of Django's ``View.as_view()``.
        """
        super().__init__(**kwargs)
        SmarterRequestMixin.__init__(self, **kwargs)

    @property
    def formatted_class_name(self) -> str:
        """
        Return the dotted name of this class and the instance id, formatted for log messages.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterAuthenticatedWebView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def log_ready_status(self) -> None:
        """
        Log at DEBUG whether the view is ready.

        The message is created only if it will be logged.

        :returns: None.
        """
        if logger.should_log(logging.DEBUG):
            logger.debug("is %s", self.ready_state)

    def setup(self, request: HttpRequest, *args, **kwargs) -> None:
        """
        Prepare the view for a request, and find the request's user, profile and account.

        The request is marked as not being an internal api request. That mark lets the platform's own calls to its api
        views skip token authentication, so it must have a defined value before :meth:`dispatch`.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments.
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
        Handle the request, or redirect an anonymous visitor to the login page.

        :param request: The request.
        :param args: Passed to the handler.
        :param kwargs: Passed to the handler.
        :returns: The view's response, which varies on ``Cookie``, or a redirect to the login page.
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
    The base class of web console pages that require a signed-in user and are cached for each user.

    Use it for a page that is costly to render and changes rarely, if it doesn't matter that a user sees an older
    version for a while. Two decorators cache the response for ``smarter_settings.subsystem_cache_expiration`` seconds:

    - ``cache_page`` stores the rendered page in Django's cache, so that the server doesn't render it again.
    - ``cache_control`` lets the browser reuse its own copy without sending a request.

    Responses vary on the ``Cookie`` header, so each user's session has its own copy. A cached page is returned before
    :meth:`dispatch` checks that the user is signed in, so a page can still be returned until it expires. Don't use this
    class for sensitive data.
    """

    def log_ready_status(self) -> None:
        """
        Log at INFO whether the view is ready.

        The message is created only if it will be logged.

        :returns: None.
        """
        if logger.should_log(logging.INFO):
            logger.info("is %s", self.ready_state)

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Handle the request, and make a successful response vary on the ``Cookie`` header.

        :param request: The request.
        :param args: Passed to the handler.
        :param kwargs: Passed to the handler.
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
    The base class of web console views that require a signed-in user and must never be cached.

    It is the usual base class of the console's pages and of the apis that they call, because most of their content is
    private or changes often. It inherits the redirect of anonymous visitors, and the request's user and account, from
    :class:`SmarterAuthenticatedWebView`.

    ``@never_cache`` adds headers which instruct browsers and proxies not to store the response, so every request is
    handled by the view.
    """


class SmarterAdminWebView(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of web console pages that only staff may open.

    :meth:`dispatch` checks the user before anything else, and redirects those who may not open the page instead of
    showing an error:

    - An anonymous visitor is redirected to ``/login/``.
    - A signed-in user who isn't staff is redirected to the Django admin's login page, with this page as ``next``.

    Superusers need ``is_staff`` too, because only that field is checked. Responses are never cached: see
    :class:`SmarterAuthenticatedNeverCachedWebView`.
    """

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Handle the request of a staff user, and redirect anyone else to a login page.

        :param request: The request.
        :param args: Passed to the handler.
        :param kwargs: Passed to the handler.
        :returns: The view's response, which varies on ``Cookie``, or a redirect that isn't cached.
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
    The base class of JSON apis that a deployed LLMClient serves to the public, whose clients may be anonymous.

    An example is the configuration api of a web page that embeds Smarter Chat. The page's visitors aren't users of the
    web console, so a redirect to its login page would be useless to them. This class therefore never redirects, and
    accepts anonymous requests. The subclass knows the resource, and decides in its ``dispatch()`` whether the request
    may proceed, usually with :attr:`is_authenticated`. If not, it returns a JSON error.

    - **CSRF exempt**: the clients send an api key or no credentials at all, and not the web console's session.
    - **Never cached**: responses also vary on ``Cookie``, so that one client's data is never returned to another.
    - **Rate limited**: as with Django REST Framework's views, the limit applies to the user, or to the IP address of an
      anonymous client (:func:`smarter.lib.django.throttling.throttle_wait`). A request over the limit receives
      :meth:`throttled_response`, and its handler doesn't run.

    The request's user, profile and account are available from
    :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and are empty for an anonymous request. A
    subclass whose ``dispatch()`` does costly work should call :meth:`throttle` first.
    """

    def __init__(self, **kwargs):
        """
        Initialize both base classes, and the state of the rate limit check.

        :param kwargs: The keyword arguments of Django's ``View.as_view()``.
        """
        super().__init__(**kwargs)
        SmarterRequestMixin.__init__(self, **kwargs)
        self._throttle_checked: bool = False
        """Whether :meth:`throttle` has checked this request against its rate limits."""
        self._throttle_wait: Optional[int] = None
        """The seconds to wait before retrying, from the check, or None if the request isn't throttled."""

    @classmethod
    def as_view(cls, **initkwargs):
        """
        Return the view function, which is exempt from CSRF protection.

        The exemption is set here, as Django REST Framework's ``APIView`` does, and not with
        ``@method_decorator(csrf_exempt, name="dispatch")``. Django copies that decorator's mark from the most derived
        ``dispatch()``, so a subclass that overrides the method would lose it.

        :param initkwargs: The view's class attributes to override, as for ``View.as_view()``.
        :returns: The view function.
        """
        view = super().as_view(**initkwargs)
        view.csrf_exempt = True  # type: ignore[attr-defined]
        return view

    @property
    def formatted_class_name(self) -> str:
        """
        Return the dotted name of this class and the instance id, formatted for log messages.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterOptionallyAuthenticatedApiView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def is_authenticated(self) -> bool:
        """
        Return whether the request is authenticated, by the web console's session or by an api key.

        :returns: True for an authenticated user.
        """
        user = getattr(self.smarter_request, "user", None)
        return bool(user and getattr(user, "is_authenticated", False))

    def setup(self, request: HttpRequest, *args, **kwargs) -> None:
        """
        Prepare the view for a request, and find the request's user, profile and account, if it has any.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments.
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
        Handle the request, whether or not it is authenticated, unless it exceeds its rate limit.

        :param request: The request.
        :param args: Passed to the handler.
        :param kwargs: Passed to the handler.
        :returns: The view's response, or :meth:`throttled_response`. Either varies on ``Cookie``.
        """
        response: Optional[HttpResponseBase] = self.throttle(request)
        if response is None:
            response = super().dispatch(request, *args, **kwargs)
        patch_vary_headers(response, ["Cookie"])
        return response

    def throttle(self, request: HttpRequest) -> Optional[HttpResponse]:
        """
        Return the response to a request that exceeds its rate limit, or None if the request may proceed.

        :meth:`dispatch` calls it before the handler runs. A subclass whose ``dispatch()`` does costly work before it
        calls ``super().dispatch()``, e.g. queries or creating rows, calls it first, so that a throttled request does
        none of that work. The request is counted only once, however often the method is called.

        :param request: The request.
        :returns: :meth:`throttled_response` if the request exceeds its rate limit, or None.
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
        Return the response to a request that exceeds its rate limit.

        :param request: The request.
        :param wait: The number of seconds after which the client may try again.
        :returns: HTTP 429 Too Many Requests, with a ``Retry-After`` header.
        """
        response = JsonResponse(
            {"detail": f"Request was throttled. Expected available in {wait} seconds."},
            status=HTTPStatus.TOO_MANY_REQUESTS,
        )
        response["Retry-After"] = str(wait)
        return response
