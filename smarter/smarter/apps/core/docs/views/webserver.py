# pylint: disable=W0613
"""
The site's utility endpoints: what crawlers, browsers and Kubernetes request from a web server.

Django serves these files and health checks itself, at the root of the platform's host:

- **For search engines**: :class:`RobotsTxtView` says which pages a crawler may visit, and :class:`SitemapXmlView`
  lists the public pages, which :func:`sitemap_pages` selects.
- **For browsers**: :class:`FaviconView` returns the site's icon.
- **For Kubernetes**: :class:`HealthzView` and :class:`ReadinessView` answer the probes that decide whether a pod is
  restarted, and whether it receives traffic.

:mod:`smarter.urls.console` mounts all of them, and none requires a login.
"""

import os
from datetime import datetime

from django.http import FileResponse, HttpResponse
from django.views import View

from smarter.apps.core.docs.urls import DocsReverseNames
from smarter.common.conf import smarter_settings
from smarter.lib.django import waffle
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.views import SmarterWebTxtView, SmarterWebXmlView


def absolute_url(path: str) -> str:
    """
    Return the absolute URL of a path on this environment's platform host.

    :param path: An absolute path, e.g. ``/docs/manifests/``.
    :returns: The URL, e.g. ``https://platform.example.com/docs/manifests/``.
    """
    return f"{smarter_settings.environment_url.rstrip('/')}{path}"


def sitemap_pages() -> list[tuple[str, str]]:
    """
    Return the pages that ``sitemap.xml`` lists: those that a visitor can read without signing in.

    The list omits pages that require a login, redirects, machine-readable files such as ``openapi.json``, and pages
    that ``robots.txt`` disallows, such as ``/login/``. The sign-up page is included only while the
    ``ENABLE_ACCOUNT_REGISTRATION`` switch is on, because it answers ``404`` otherwise.

    :returns: A path and a priority for each page, e.g. ``("/docs/manifests/", "0.8")``.
    """
    # smarter.urls.console imports this module.
    from smarter.urls.console import (  # pylint: disable=import-outside-toplevel
        ConsoleReverseNames,
    )

    docs = DocsReverseNames.namespace
    pages = [
        (reverse(docs, DocsReverseNames.example_manifests), "0.8"),
        (reverse(docs, DocsReverseNames.json_schemas), "0.8"),
        (reverse(docs, DocsReverseNames.openapi), "0.8"),
    ]
    # the sign-up page answers 404 while registration is switched off.
    if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_ACCOUNT_REGISTRATION):
        pages.append((reverse(ConsoleReverseNames.register_view), "0.5"))
    return pages


class RobotsTxtView(SmarterWebTxtView):
    """
    The instructions for web crawlers, such as those of search engines: ``GET /robots.txt``.

    A crawler reads this file to learn which parts of a site it should skip. Smarter's excludes ``/admin/``, ``/login/``
    and ``/dashboard/``, allows everything else, and states where the sitemap is. The file is only a request to
    well-behaved crawlers, and protects nothing.

    The view renders the ``robots.txt`` template. Anyone may request it.
    """

    template_path = "robots.txt"

    def get(self, request):
        """
        Render ``robots.txt`` with the sitemap's absolute URL, which the robots exclusion standard requires.

        :param request: The request.
        :returns: The file, as plain text.
        """
        # smarter.urls.console imports this module.
        from smarter.urls.console import (  # pylint: disable=import-outside-toplevel
            ConsoleReverseNames,
        )

        self.context = {"sitemap_url": absolute_url(reverse(ConsoleReverseNames.sitemap_xml))}
        return super().get(request)


class SitemapXmlView(SmarterWebXmlView):
    """
    The list of the pages that search engines should find: ``GET /sitemap.xml``.

    It contains the indexes of the documentation and the OpenAPI page, and the sign-up page while registration is open.

    The view renders the ``sitemap.xml`` template with the pages that :func:`sitemap_pages` returns. Anyone may request
    it. :class:`RobotsTxtView` tells crawlers its address.
    """

    template_path = "sitemap.xml"

    def get(self, request):
        """
        Render ``sitemap.xml`` with the absolute URLs of the pages.

        Every page is given the first day of the current month as its modification date, and a monthly change frequency.

        :param request: The request.
        :returns: The sitemap, as XML.
        """
        self.context = {
            "urls": [{"loc": absolute_url(path), "priority": priority} for path, priority in sitemap_pages()],
            "lastmod": datetime.now().strftime("%Y-%m-01"),
            "changefreq": "monthly",
        }
        return super().get(request)


class FaviconView(View):
    """
    The site's icon, which browsers show on tabs and bookmarks: ``GET /favicon.png``.

    The view returns ``favicon.ico`` from Smarter's static images, with the content type of an icon, despite the
    ``.png`` in its URL. Anyone may request it.
    """

    def get(self, request, *args, **kwargs):
        """
        Return the icon.

        The file's path is relative to the working directory of the server.

        :param request: The request.
        :param args: The URL's positional arguments, of which there are none.
        :param kwargs: The URL's keyword arguments, of which there are none.
        :returns: The contents of ``favicon.ico``.
        """
        file_path = os.path.join("smarter", "static", "images", "logo", "favicon.ico")
        return FileResponse(open(file_path, "rb"), content_type="image/x-icon")


class HealthzView(View):
    """
    The liveness check, with which Kubernetes finds out whether a server process still responds: ``GET /healthz/``.

    Kubernetes requests this path repeatedly, and restarts a pod that stops answering. The answer must therefore depend
    on nothing but the process itself. If it needed the database, a slow database would cause healthy pods to be
    restarted.

    For that reason, a deployed pod doesn't use this view. :class:`~smarter.lib.django.healthz.HealthzASGIMiddleware`
    answers the path before the request reaches Django. The view answers only where that middleware isn't installed in
    front of Django, with the same ``200`` and ``OK``.
    """

    def get(self, request, *args, **kwargs):
        """
        Return ``OK``, as plain text.

        :param request: The request.
        :param args: The URL's positional arguments, of which there are none.
        :param kwargs: The URL's keyword arguments, of which there are none.
        :returns: The response, whose status is ``200``.
        """
        return HttpResponse("OK", content_type="text/plain")


class ReadinessView(View):
    """
    The readiness check, with which Kubernetes finds out whether a pod can serve requests: ``GET /readiness/``.

    A pod can be alive and yet unable to do useful work, for example while its database doesn't respond. Kubernetes
    sends traffic to a pod only while this check succeeds, but doesn't restart a pod that fails it. :class:`HealthzView`
    answers the other question, whether to restart the pod.

    The view itself checks nothing. The request passes through Django and its middleware, so a pod whose Redis or
    database has stalled fails the check.

    An earlier design created an ``LLMClientHelper`` here, to load the objects that the first requests need. It was
    abandoned in August 2025, because the cost of creating the object outweighed the benefit.
    """

    def get(self, request, *args, **kwargs):
        """
        Return ``OK``, as plain text.

        :param request: The request.
        :param args: The URL's positional arguments, of which there are none.
        :param kwargs: The URL's keyword arguments, of which there are none.
        :returns: The response, whose status is ``200``.
        """
        # LLMClientHelper(request=request)
        return HttpResponse("OK", content_type="text/plain")
