"""
Base classes for the views that render a Django template, and control of browser caching.

Most pages of the web console belong to a React app. Django renders the others, e.g. ``robots.txt``, the sitemap, pages
that emails link to and error pages. A view for one of them inherits from the base class for its format, and sets the
path of its template:

.. code-block:: python

    class RobotsTxtView(SmarterWebTxtView):
        template_path = "robots.txt"

- :class:`SmarterWebHtmlView` renders HTML, and :class:`SmarterNeverCachedWebView` renders HTML that browsers must not
  cache.
- :class:`SmarterWebTxtView` renders plain text, and :class:`SmarterWebXmlView` renders XML.
- :func:`smarter_cache_page_by_user` caches the response of a view separately for each user.

These classes don't require the user to be signed in. The base classes for that are in
:mod:`smarter.apps.core.account.views.base`.
"""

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
    Return whether the debug messages of this module are logged.

    It is the condition of the module's logger.

    :param level: The log level of the message, which is ignored.
    :returns: True if the ``VIEW_LOGGING`` waffle switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.VIEW_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

HTML_COMMENT_PATTERN = re.compile(r"<!--.*?-->")
"""Matches a single-line HTML comment."""

cache_prefix = f"{__name__}.smarter_cache_page_by_user"
"""The prefix of the cache keys of :func:`smarter_cache_page_by_user`."""


def redirect_and_expire_cache(path: str = "/") -> HttpResponseRedirect:
    """
    Redirect the client with a response that browsers and proxies must not store.

    Without these headers, a browser could repeat the redirect from its cache. For example, a user who was sent to the
    login page would be sent there again after they have signed in.

    :param path: The path to which the client is redirected.
    :returns: The redirect response, with status ``302``.
    """
    response = redirect(path)
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


def smarter_cache_page_by_user(timeout: int) -> Callable[[Callable], Callable]:
    """
    Cache the response of a view separately for each user.

    This decorator applies Django's ``cache_page`` with a key prefix that contains the id of the user. All anonymous
    users share the same entry. Responses are cached only if the ``ENABLE_SMARTER_PAGE_CACHING`` waffle switch is
    active.

    Example:

    .. code-block:: python

        @method_decorator(smarter_cache_page_by_user(60 * 15), name="dispatch")
        class MyView(SmarterAuthenticatedWebView):
            ...

    :param timeout: The cache timeout, in seconds.
    :returns: A decorator for view functions.
    """

    def decorator(view_func):
        """
        Wrap a view so that its response is cached for each user.

        :param view_func: The view function.
        :returns: The wrapped view, which has an ``invalidate()`` function.
        """

        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            """
            Return the cached response for the user and the path, or call the view and cache its response.

            The view is always called while the page caching switch is inactive. Anonymous visitors share one entry per
            path.

            :param request: The request.
            :param args: The view's positional arguments.
            :param kwargs: The view's keyword arguments.
            :returns: The response.
            """
            if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_SMARTER_PAGE_CACHING):
                return view_func(request, *args, **kwargs)
            path = str(request.path).replace("/", ".").strip(".")
            if hasattr(request, "user") and isinstance(request.user, User) and request.user.is_authenticated:
                key_prefix = f"{cache_prefix}.user_{request.user.id}.{path}"  # type: ignore[union-attr]
            else:
                key_prefix = f"{cache_prefix}.user_anon.{path}"
            return cache_page(timeout, key_prefix=key_prefix)(view_func)(request, *args, **kwargs)

        def invalidate(request: HttpRequest, *args, **kwargs):
            """
            Delete the cache entry whose key is the prefix for the request's user and path.

            It does nothing while the page caching switch is inactive.

            :param request: The request.
            :param args: Unused.
            :param kwargs: Unused.
            """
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
    The common base class of the views that render a template.

    It provides :meth:`render_clean_html`, which renders the template, and removes comments and unnecessary whitespace.
    Developers can therefore write comments in templates without publishing them. Use one of the subclasses, which also
    implement ``get()`` and set the content type.
    """

    _ready: bool = False
    template_path: str = ""
    """The path of the template, relative to the ``templates`` folder.

    Subclasses set it.
    """

    context: SmarterDictType = {}
    """The variables of the template.

    All instances share this dictionary, so a view must not modify it.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        The formatted name of the class for log messages, including the id of the instance.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{SmarterView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)

    @property
    def ready(self) -> bool:
        """
        Whether the view is ready to process requests.

        :returns: True if the view is ready.
        """
        return self._ready

    def remove_comments(self, html: str) -> str:
        """
        Remove the HTML comments that begin and end on the same line.

        .. code-block:: python

            SmarterView().remove_comments("<p>Hello</p><!-- internal note -->")  # "<p>Hello</p>"

        :param html: The HTML.
        :returns: The HTML without these comments. A comment that spans several lines remains.
        """
        return HTML_COMMENT_PATTERN.sub("", html)

    def minify_html(self, html: str) -> str:
        """
        Remove the whitespace between the tags of an HTML document.

        The document isn't parsed. :class:`~smarter.lib.django.middleware.html_minify.HTMLMinifyMiddleware` removes any
        remaining comments.

        :param html: The HTML.
        :returns: The minified HTML.
        """
        minified_html = strip_spaces_between_tags(html)
        return minified_html

    def render_clean_html(
        self, request: HttpRequest, template_path: str, context: Optional[SmarterDictType] = None
    ) -> Union[str, HttpResponse]:
        """
        Render a template, and remove comments and whitespace between tags.

        :param request: The HTTP request.
        :param template_path: The path of the template.
        :param context: The template context. Defaults to the context of the view.
        :returns: The HTML, or a ``500`` response if the template can't be rendered.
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
    """
    The base class of views that render an XML document, e.g. a sitemap.

    The document is returned exactly as the template renders it, because whitespace can be significant in XML.
    """

    def get(self, request: HttpRequest) -> HttpResponse:
        """
        Render the template of the view, without removing comments or whitespace.

        :param request: The HTTP request.
        :returns: The response.
        """
        return render(request=request, template_name=self.template_path, context=self.context)

    @property
    def formatted_class_name(self) -> str:
        """
        The formatted name of the class for log messages, including the id of the instance.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{SmarterWebXmlView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)


class SmarterWebTxtView(SmarterView):
    """
    The base class of views that render a plain text document, e.g. ``robots.txt``.

    The response has the content type ``text/plain``, so that a browser displays the text instead of interpreting it as
    HTML.
    """

    def get(self, request: HttpRequest) -> HttpResponse:
        """
        Render the template of the view as ``text/plain``.

        :param request: The HTTP request.
        :returns: The response, or a ``500`` response if the template can't be rendered.
        """
        minified_html = self.render_clean_html(request, template_path=self.template_path, context=self.context)
        if isinstance(minified_html, HttpResponse):
            return minified_html
        return HttpResponse(content=minified_html, content_type="text/plain")

    @property
    def formatted_class_name(self) -> str:
        """
        The formatted name of the class for log messages, including the id of the instance.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{SmarterWebTxtView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)


class SmarterWebHtmlView(SmarterView):
    """
    The base class of views that render an HTML page.

    Comments and the whitespace between tags are removed from the page. A subclass sets
    :attr:`~SmarterView.template_path`, and overrides :meth:`get` if its context depends on the request:

    .. code-block:: python

        class AboutView(SmarterWebHtmlView):
            template_path = "about.html"

            def get(self, request, *args, **kwargs):
                return self.clean_http_response(request, self.template_path, context={"year": 2026})
    """

    @property
    def formatted_class_name(self) -> str:
        """
        The formatted name of the class for log messages, including the id of the instance.

        :returns: The formatted name.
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
        Render a template with :meth:`render_clean_html`, and return it as an HTML response.

        :param request: The HTTP request.
        :param template_path: The path of the template.
        :param args: Ignored.
        :param context: The template context. Defaults to the context of the view.
        :param kwargs: Ignored.
        :returns: The response, or a ``500`` response if the template can't be rendered.
        """
        minified_html = self.render_clean_html(request, template_path, context)
        if isinstance(minified_html, HttpResponse):
            # an error response. Wrapping it would turn a 500 into a 200 whose body is its repr.
            return minified_html
        return HttpResponse(content=minified_html, content_type="text/html")

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Render the template of the view.

        :param request: The HTTP request.
        :param args: Additional positional arguments for :meth:`clean_http_response`.
        :param kwargs: Additional keyword arguments for :meth:`clean_http_response`.
        :returns: The response, or ``405 Method Not Allowed`` if the view has no template, e.g. an API that supports
            only ``POST``.
        """
        if not self.template_path:
            return self.get_not_allowed(request, *args, **kwargs)
        return self.clean_http_response(request, self.template_path, *args, context=self.context, **kwargs)

    def get_not_allowed(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return a ``405 Method Not Allowed`` response for a view without a template.

        Since this class defines :meth:`get`, Django considers the ``GET`` and ``HEAD`` methods to be supported. They
        are therefore removed from the ``Allow`` header.

        :param request: The HTTP request.
        :param args: Additional positional arguments for :meth:`http_method_not_allowed`.
        :param kwargs: Additional keyword arguments for :meth:`http_method_not_allowed`.
        :returns: The response, whose ``Allow`` header lists the methods that the view supports.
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
    The base class of public HTML pages that browsers and proxies must not cache.

    Use it for a page whose content depends on the user or on a token in its URL, e.g. the page for unsubscribing from
    emails. For a page that also requires authentication, use
    :class:`~smarter.apps.core.account.views.base.SmarterAuthenticatedNeverCachedWebView`.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        The formatted name of the class for log messages, including the id of the instance.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{SmarterNeverCachedWebView.__name__}[{id(self)}]"
        return logging.SmarterFormattedText.text(class_name)
