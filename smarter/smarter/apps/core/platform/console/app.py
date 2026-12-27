"""
Serves the page of the web console, a React application that runs in the browser.

People use Smarter through the web console: they sign in, chat with an LLMClient, and manage their resources. The
console is one page. Whichever path a person opens, e.g. ``/login/`` or ``/secret/``, the browser receives the same
small HTML file, which loads the application, and the application shows the right screen. Django's part is to answer all
those paths with that file.

**What it provides**

- :class:`ConsoleAppView` is the view of every console path.
- :func:`console_index_html` reads the page. :func:`with_static_url`, :func:`with_silent_splash` and
  :func:`with_csp_nonce` each adapt it to the request.
- :func:`mark_console_uploaded` and :func:`console_on_cdn` record and tell whether the console's scripts are on the CDN.

**How it works**

For example, a user opens the link in a password reset email:

1. Django finds the path in its URL configuration. The path has had the same name since Django rendered the pages
   itself, so emails, settings and templates still find it.
2. :class:`ConsoleAppView` reads the console's ``index.html``. ``make console`` installs a release of the console in
   ``static/react/@smarter/console/``, and ``collectstatic`` copies it to ``STATIC_ROOT``.
3. The user isn't signed in, so the page is returned without its splash screen. The page's inline scripts get the
   request's nonce, without which the browser's Content Security Policy would report them.
4. The browser loads the scripts, and the console's router shows the form for a new password.

**Rules**

- While ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is on, the browser loads the scripts and styles from the CDN. A
  deployment starts new servers before ``initialize_platform`` uploads their files, so until the upload is finished,
  each server returns the scripts itself. The page, the cookies and the API always come from the platform's own host.
- The page is never cached, so a new release of the console reaches people with their next visit.

**Where the rest is**

- :doc:`ADR-035 </adr/035-single-page-app>` explains why the console is a single page.
- The record of the uploaded files is in :mod:`smarter.lib.django.static_storage`.
- What the console shows about the signed-in user comes from ``GET /api/web/session/``
  (:mod:`smarter.apps.backoffice.console.session`).
"""

import re
from http import HTTPStatus
from pathlib import Path
from typing import Optional

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.middleware.csp import get_nonce
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from smarter.lib import logging
from smarter.lib.django.static_storage import is_uploaded, mark_uploaded

logger = logging.getSmarterLogger(__name__)

CONSOLE_INDEX_PATH = Path("react") / "@smarter" / "console" / "index.html"
"""The console's page, relative to ``STATIC_ROOT``."""

BUILT_STATIC_URL = "/static/"
"""The prefix of the urls of the console's built page, which Vite's ``base`` sets."""


CONSOLE_SCRIPT = re.compile(r'<script type="module"[^>]* src="/static/(react/@smarter/console/assets/[^"]+\.js)"')
"""The console's main script in its built page, relative to the static files' root."""


def console_script(html: str) -> Optional[str]:
    """
    Return the console's main script, which identifies its build: Vite puts a hash of the content in its name.

    :param html: The built page.
    :returns: Its name relative to the static files' root, e.g. ``react/@smarter/console/assets/index-DlE53XQD.js``,
        or None for a page that has none.
    """
    match = CONSOLE_SCRIPT.search(html)
    if match is None:
        return None
    return match.group(1)


def console_on_cdn(html: str) -> bool:
    """
    Return whether the console's page loads its scripts and styles from the CDN.

    :param html: The built page.
    :returns: True if ``STATIC_URL`` is the CDN's and this build is on its bucket. Otherwise False, and the server
        serves them from ``/static/``.
    """
    if settings.STATIC_URL == BUILT_STATIC_URL:
        return False
    script = console_script(html)
    if script is None:
        return False
    return is_uploaded(script)


def mark_console_uploaded() -> Optional[str]:
    """
    Record that the console's build is on the CDN's bucket.

    ``initialize_platform`` calls it once it has uploaded the static files.

    :returns: The build's main script, or None when the console isn't built.
    """
    html = console_index_html()
    if html is None:
        return None
    script = console_script(html)
    if script is None:
        return None
    mark_uploaded(script)
    return script


def with_static_url(html: str, static_url: str) -> str:
    """
    Return the console's page, with its scripts' and styles' URLs under ``static_url``.

    :param html: The built page, whose URLs start with ``/static/``.
    :param static_url: Django's ``STATIC_URL``, e.g. ``https://cdn.platform.example.com/static/``.
    :returns: The page, with each ``src`` and ``href`` attribute's ``/static/`` replaced by ``static_url``,
        or unchanged if ``static_url`` is ``/static/``.
    """
    if static_url == BUILT_STATIC_URL:
        return html
    for attribute in ("src", "href"):
        built = f'{attribute}="{BUILT_STATIC_URL}'
        served = f'{attribute}="{static_url}'
        html = html.replace(built, served)
    return html


SPLASH_ELEMENT = '<div id="smarter-splash"'
"""The start of the splash's element in the console's built page."""

SILENT_SPLASH_ELEMENT = '<div id="smarter-splash" class="smarter-splash-silent"'
"""The same, with the class that hides the splash: the console's index.html defines it."""


def with_silent_splash(html: str) -> str:
    """
    Return the console's page, with its splash screen hidden.

    The splash shows while the console loads a signed-in user's session and first page. A visitor who isn't signed in is
    on their way to a sign-in page, whatever the path, which shows as soon as its stylesheets have loaded, without the
    splash. The page's own inline script does the same by path, for the sign-in paths only: it can't tell that a visitor
    of ``/dashboard/`` isn't signed in.

    :param html: The built page.
    :returns: The page, with the splash's element marked silent, or unchanged if it has no splash.
    """
    silent = html.replace(SPLASH_ELEMENT, SILENT_SPLASH_ELEMENT, 1)
    return silent


INLINE_ELEMENTS = ("<script>", "<style>")
"""The opening tags of the console's built page's inline scripts and styles, which carry no attributes."""


def with_csp_nonce(html: str, nonce: Optional[str]) -> str:
    """
    Return the console's page, with the request's Content Security Policy nonce on its inline scripts and styles.

    ``ContentSecurityPolicyMiddleware`` gives each request a nonce, and puts it in the policy's ``script-src`` (see
    ``SECURE_CSP_REPORT_ONLY``). A template reads it as ``{{ csp_nonce }}``. The console's page isn't a template, so its
    inline elements get it here.

    :param html: The built page.
    :param nonce: The request's nonce, or None if the middleware isn't installed.
    :returns: The page, with ``nonce="..."`` on each attribute-less ``<script>`` and ``<style>``, or unchanged without a
        nonce.
    """
    if nonce is None:
        return html
    for element in INLINE_ELEMENTS:
        tag_name = element[1:-1]
        with_nonce = f'<{tag_name} nonce="{nonce}">'
        html = html.replace(element, with_nonce)
    return html


def console_index_html() -> Optional[str]:
    """
    Return the console's built ``index.html``, from ``STATIC_ROOT``.

    It is read on each request, rather than cached, so that a new build takes effect at once. It is a small file.

    :returns: The page, or None if the console hasn't been built and collected.
    """
    index_path = Path(settings.STATIC_ROOT) / CONSOLE_INDEX_PATH
    if not index_path.is_file():
        return None
    return index_path.read_text(encoding="utf-8")


@method_decorator(never_cache, name="dispatch")
@method_decorator(ensure_csrf_cookie, name="dispatch")
class ConsoleAppView(View):
    """
    The view of every path of the web console: it returns the console's page, and the browser does the rest.

    A person who opens ``/login/``, or a colleague's link to a Secret, reaches this view. It returns the same page for
    each path, signed in or not. The console, which then runs in the browser, reads the path, asks the API who the
    person is, and shows the screen or the sign-in form. The page contains no data about anyone.

    **How it is used**

    - A path that needs nothing else uses the view directly: ``path("login/", ConsoleAppView.as_view(), name=...)``.
    - An app's list or detail page has a subclass of its own, such as
      :class:`~smarter.apps.core.secret.views.detailview.SecretDetailView`. It has a docstring and no code, and exists
      so that the path's name can be derived from the class's.

    **What a client can rely on**

    - The page is never cached. Its scripts and styles have a hash in their names, and are cached as other static files
      are.
    - The response sets the CSRF cookie, which the console needs for its first ``POST``.
    - Only ``GET`` and ``HEAD`` are allowed. The answer is ``503`` if the console isn't installed on the server.
    """

    http_method_names = ["get", "head"]

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the console's page, whatever the path's arguments, e.g. a password reset link's.

        A visitor who isn't signed in gets it without the splash screen (:func:`with_silent_splash`).

        :param request: The request.
        :param args: The positional arguments of the path, which the console reads from the URL itself.
        :param kwargs: The keyword arguments of the path, which the console reads from the URL itself.
        :returns: The page, or ``503`` if the console isn't in ``STATIC_ROOT``, which ``make console`` and
            ``collectstatic`` fix.
        """
        html = console_index_html()
        if html is None:
            logger.error(
                "%s is missing. Run make console, and then make collectstatic.",
                Path(settings.STATIC_ROOT) / CONSOLE_INDEX_PATH,
            )
            return HttpResponse(
                "The web console hasn't been built.",
                status=HTTPStatus.SERVICE_UNAVAILABLE,
                content_type="text/plain; charset=utf-8",
            )
        page = html
        if console_on_cdn(html):
            page = with_static_url(page, settings.STATIC_URL)
        if not request.user.is_authenticated:
            page = with_silent_splash(page)
        lazy_nonce = get_nonce(request)
        nonce: Optional[str] = None
        if lazy_nonce is not None:
            # Django's LazyNonce is false until it is first read: reading it puts it in the policy.
            nonce = str(lazy_nonce)
        page = with_csp_nonce(page, nonce)
        return HttpResponse(page, content_type="text/html; charset=utf-8")
