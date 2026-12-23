"""Django template and view helper functions."""

import re
from collections.abc import Callable
from functools import wraps
from http import HTTPStatus
from typing import Optional, Union

from cache_results import lazy_cache
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.utils.html import strip_spaces_between_tags
from django.views import View
from django.views.decorators.cache import cache_page, never_cache

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from . import waffle


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Check if logging should be done based on the waffle switch.

    :param level: The log level of the message. It is ignored: the switch turns every level on or off.
    :returns: True if the ``VIEW_LOGGING`` waffle switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.VIEW_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

HTML_COMMENT_PATTERN = re.compile(r"<!--.*?-->")
"""Matches an html comment, for :meth:`SmarterView.remove_comments`."""

cache_prefix = f"{__name__}.smarter_cache_page_by_user"


def redirect_and_expire_cache(path: str = "/") -> HttpResponseRedirect:
    """
    Redirect to the given path, with headers that tell browsers and proxies not to cache the redirect.

    :param path: The path to redirect to.
    :returns: The redirect response.
    """
    response = redirect(path)
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


def smarter_cache_page_by_user(timeout: int) -> Callable[[Callable], Callable]:
    """
    Decorator to cache a view's response based on the authenticated user.

    This decorator applies Django's ``cache_page`` decorator with a cache key
    that is unique to each user. Authenticated users will have their
    responses cached separately, while anonymous users will share a single
    cache entry. Caching is skipped unless the ``ENABLE_SMARTER_PAGE_CACHING``
    waffle switch is active. The decorated view has an ``invalidate(request)``
    function that deletes the request's cache entry.

    Example:

    .. code-block:: python

        @method_decorator(smarter_cache_page_by_user(60 * 15), name="dispatch")
        class MyView(SmarterAuthenticatedWebView):
            ...

    :param timeout: The cache timeout in seconds.
    :returns: A decorator that can be applied to a Django view function or method.
    """

    def decorator(view_func):

        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_SMARTER_PAGE_CACHING):
                return view_func(request, *args, **kwargs)
            path = str(request.path).replace("/", ".").strip(".")
            if hasattr(request, "user") and isinstance(request.user, User) and request.user.is_authenticated:
                key_prefix = f"{cache_prefix}.user_{request.user.id}.{path}"  # type: ignore[union-attr]
            else:
                key_prefix = f"{cache_prefix}.user_anon.{path}"
            return cache_page(timeout, key_prefix=key_prefix)(view_func)(request, *args, **kwargs)

        def invalidate(request: HttpRequest, *args, **kwargs):
            if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_SMARTER_PAGE_CACHING):
                return
            if request:
                path = str(request.path).replace("/", ".").strip(".")
                if hasattr(request, "user") and isinstance(request.user, User) and request.user.is_authenticated:
                    key_prefix = f"{cache_prefix}.user_{request.user.id}.{path}"  # type: ignore[union-attr]
                else:
                    key_prefix = f"{cache_prefix}.user_anon.{path}"
                hit = lazy_cache.get(key_prefix)
                if hit is not None:
                    lazy_cache.delete(key_prefix)
                    logger.info(
                        "cache invalidated for key_prefix: %s",
                        key_prefix,
                    )

        wrapper.invalidate = invalidate  # type: ignore[attr-defined]
        return wrapper

    return decorator


# ------------------------------------------------------------------------------
# Web Views
# ------------------------------------------------------------------------------
class SmarterView(View):
    """
    The foundational base view for all Smarter platform views.

    This class serves as the root for every view within the Smarter application, providing a
    unified interface and shared functionality for web, XML, and text-based views.

    All other view classes in the platform are designed to extend this base, inheriting its
    core logic and conventions. This approach centralizes common behaviors, such as context management,
    template rendering, HTML minification, and logging, enabling maintainable and scalable
    development across the platform.

    The ``SmarterView`` class is intended to be subclassed, allowing developers to build
    specialized views while leveraging the robust foundation it provides. It encapsulates
    essential mechanisms for error handling, template processing, and integration with platform-wide
    configuration, making it the cornerstone of the Smarter view architecture.
    """

    _ready: bool = False
    template_path: str = ""
    context: SmarterDictType = {}

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)

    @property
    def ready(self) -> bool:
        """
        Return True if the view is ready to handle requests, False otherwise.

        This can be used to check if the necessary context or data is available before processing a request.

        :returns: True if the view is ready.
        """
        return self._ready

    def remove_comments(self, html: str) -> str:
        """
        Remove HTML comments from an html string.

        :param html: The HTML string from which to remove comments.
        :returns: The HTML string without comments.
        """
        return HTML_COMMENT_PATTERN.sub("", html)

    def minify_html(self, html: str) -> str:
        """
        Minify an html string, by removing the whitespace between tags.

        It is one regular expression, not a parse: :class:`~smarter.lib.django.middleware.html_minify.HTMLMinifyMiddleware`
        parses every html response anyway.

        :param html: The HTML string to minify.
        :returns: The minified HTML string.
        """
        minified_html = strip_spaces_between_tags(html)
        return minified_html

    def render_clean_html(
        self, request: HttpRequest, template_path: str, context: Optional[SmarterDictType] = None
    ) -> Union[str, HttpResponse]:
        """
        Render a template as a string, with comments removed and minified.

        :param request: The HTTP request object.
        :param template_path: The path to the template to render.
        :param context: The context to use for rendering the template, or the view's context if None or empty.
        :returns: The rendered, cleaned HTML string, or a 500 response if the template could not be rendered.
        """
        context = context or self.context
        response = None
        try:
            response = render(request=request, template_name=template_path, context=context)
        # pylint: disable=W0718
        except Exception as e:
            logger.error(
                "%s, %s. error: %s",
                request.build_absolute_uri(),
                template_path,
                e,
                exc_info=True,
            )
            return HttpResponse(status=HTTPStatus.INTERNAL_SERVER_ERROR)

        html = response.content.decode(response.charset)
        html_no_comments = self.remove_comments(html=html)
        minified_html = self.minify_html(html=html_no_comments)
        return minified_html


class SmarterWebXmlView(SmarterView):
    """Base view for smarter xml web views."""

    def get(self, request: HttpRequest) -> HttpResponse:
        """
        Render ``template_path`` with the view's context.

        :param request: The request.
        :returns: The rendered response.
        """
        return render(request=request, template_name=self.template_path, context=self.context)

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterWebXmlView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)


class SmarterWebTxtView(SmarterView):
    """Base view for smarter text web views."""

    def get(self, request: HttpRequest) -> HttpResponse:
        """
        Render ``template_path`` without comments and minified, as ``text/plain``.

        :param request: The request.
        :returns: The text response, or a 500 response if rendering failed.
        """
        minified_html = self.render_clean_html(request, template_path=self.template_path, context=self.context)
        if isinstance(minified_html, HttpResponse):
            return minified_html
        return HttpResponse(content=minified_html, content_type="text/plain")

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterWebTxtView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)


class SmarterWebHtmlView(SmarterView):
    """
    Base view for smarter web views.

    Includes helpers for rendering, minifying and stripping out developer comments.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterWebHtmlView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)

    # pylint: disable=W0613
    def clean_http_response(
        self,
        request: HttpRequest,
        template_path: str,
        *args,
        context: Optional[SmarterDictType] = None,
        **kwargs,
    ) -> HttpResponse:
        """
        Render a template and return an HttpResponse with comments removed.

        :param request: The HTTP request object.
        :param template_path: The path to the template to render.
        :param args: Ignored.
        :param context: The context to use for rendering the template.
        :param kwargs: Ignored.
        :returns: An HttpResponse with the cleaned HTML content, or the error response of
            :meth:`render_clean_html` if the template could not be rendered.
        """
        minified_html = self.render_clean_html(request, template_path, context)
        if isinstance(minified_html, HttpResponse):
            # an error response. Wrapping it would turn a 500 into a 200 whose body is its repr.
            return minified_html
        return HttpResponse(content=minified_html, content_type="text/html")

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Handle GET requests and return a cleaned HttpResponse.

        A view without a template, e.g. a JSON api that only answers POST, has nothing to render, so
        a GET receives 405 Method Not Allowed instead of a 500 (issue #963).

        :param request: The HTTP request object.
        :param args: Passed to :meth:`clean_http_response`.
        :param kwargs: Passed to :meth:`clean_http_response`.
        :returns: An HttpResponse with the cleaned HTML content, or a 405 response when the view
            has no template.
        """
        if not self.template_path:
            return self.get_not_allowed(request, *args, **kwargs)
        return self.clean_http_response(request, self.template_path, *args, context=self.context, **kwargs)

    def get_not_allowed(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Answer a GET to a view that has no template with 405 Method Not Allowed.

        Django's own :meth:`http_method_not_allowed` never runs for these views, because this class
        defines :meth:`get`. Its ``Allow`` header would list GET and HEAD, so they are removed.

        :param request: The HTTP request object.
        :param args: Passed to :meth:`http_method_not_allowed`.
        :param kwargs: Passed to :meth:`http_method_not_allowed`.
        :returns: A 405 response whose ``Allow`` header lists the methods that the view handles.
        """
        response = self.http_method_not_allowed(request, *args, **kwargs)
        allowed_methods = []
        # Django's View._allowed_methods(), which django-stubs doesn't declare
        for method_name in self.http_method_names:
            method = method_name.upper()
            if hasattr(self, method_name) and method not in ("GET", "HEAD"):
                allowed_methods.append(method)
        response["Allow"] = ", ".join(allowed_methods)
        return response


@method_decorator(never_cache, name="dispatch")
class SmarterNeverCachedWebView(SmarterWebHtmlView):
    """
    A web view that is never cached, and does not require authentication.

    It extends :class:`SmarterWebHtmlView`, so anonymous users can access it. For a page that must be both
    private and never cached, use
    :class:`~smarter.apps.core.account.views.base.SmarterAuthenticatedNeverCachedWebView`, which signs the
    user in and resolves their account.

    The ``@never_cache`` decorator, applied via ``method_decorator`` to the ``dispatch`` method,
    instructs Django and downstream proxies and browsers to never cache responses from this view,
    so every response is generated fresh for each request.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name in a formatted string along with the name of this view.

        :returns: The dotted name of this view class and its instance id, formatted for logs.
        """
        class_name = f"{__name__}.{SmarterNeverCachedWebView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)
