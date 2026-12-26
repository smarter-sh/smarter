"""Test how Django serves the page of the single-page web console: its paths, splash, nonce and static urls."""

import re
import tempfile
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import Client, override_settings

from smarter.apps.core.account.models import User
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.apps.core.platform.console.app import (
    CONSOLE_INDEX_PATH,
    console_index_html,
    console_on_cdn,
    console_script,
    mark_console_uploaded,
    with_csp_nonce,
    with_silent_splash,
    with_static_url,
)
from smarter.lib.django.shortcuts import reverse
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.urls.console import ConsoleReverseNames

INDEX_HTML = '<!doctype html><html><body><div id="smarter-console-root"></div></body></html>'

# a built page with its splash, as the console's index.html has it.
SPLASH_INDEX_HTML = (
    '<!doctype html><html><body><div id="smarter-splash" role="status"></div>'
    '<div id="smarter-console-root"></div></body></html>'
)

# a built page with an inline script and style, as the console's index.html has them.
INLINE_INDEX_HTML = (
    "<!doctype html><html><head><style>#smarter-splash{color:#fff}</style>"
    '<script src="/jsi18n/"></script></head><body><div id="smarter-console-root"></div>'
    "<script>window.smarterBoot = true;</script></body></html>"
)

# a built page's head, as Vite writes it: the theme's styles, the translations, the console's script and styles.
BUILT_HEAD = (
    '<link href="/static/assets/css/style.bundle.css" rel="stylesheet" />'
    '<script src="/jsi18n/"></script>'
    '<script type="module" crossorigin src="/static/react/@smarter/console/assets/index-DlE53XQD.js"></script>'
    '<link rel="modulepreload" crossorigin href="/static/react/@smarter/console/assets/hooks-GXK4GItp.js">'
)
CDN_STATIC_URL = "https://cdn.platform.example.com/static/"
CONSOLE_APP = "smarter.apps.core.platform.console.app"


class TestConsoleApp(SmarterTestBase):
    """
    Test that the paths that the console took over are kept, and answer with the console's page.

    Emails, settings and templates link to these paths. Django returns the same uncached page for each, to visitors and
    signed-in users, and sets the CSRF cookie. :meth:`setUp` writes a small ``index.html`` in a temporary
    ``STATIC_ROOT``, in place of a built console.
    """

    def setUp(self):
        super().setUp()
        static_root = tempfile.TemporaryDirectory()
        self.addCleanup(static_root.cleanup)
        index_path = Path(static_root.name) / CONSOLE_INDEX_PATH
        index_path.parent.mkdir(parents=True)
        index_path.write_text(INDEX_HTML, encoding="utf-8")
        built = override_settings(STATIC_ROOT=static_root.name)
        built.enable()
        self.addCleanup(built.disable)
        self.client = Client()

    def console_paths(self) -> list[str]:
        reset_link = reverse(AccountReverseNames.PASSWORD_RESET_LINK, kwargs={"uidb64": "MTk1NA", "token": "abc-123"})
        return [
            reverse(ConsoleReverseNames.login_view),
            reverse(ConsoleReverseNames.register_view),
            reverse(AccountReverseNames.ACCOUNT_PASSWORD_RESET_REQUEST),
            reset_link,
            reverse(ConsoleReverseNames.doodle_view, kwargs={"day": "2026-11-03", "region": "latam"}),
        ]

    def test_paths_keep_their_urls(self):
        """The moved pages keep the paths that emails, settings and templates use."""
        self.assertEqual(
            self.console_paths(),
            [
                "/login/",
                "/register/",
                "/password-reset-request/",
                "/password-reset-link/MTk1NA/abc-123/",
                "/doodles/2026-11-03/latam/",
            ],
        )
        self.assertEqual(settings.LOGIN_URL, "/login/")

    def test_paths_serve_the_console(self):
        """Each moved path answers with the console's page, uncached, and sets the CSRF cookie."""
        for path in self.console_paths():
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, HTTPStatus.OK)
                self.assertIn("smarter-console-root", response.content.decode())
                self.assertIn("no-cache", response["Cache-Control"])
                self.assertIn(settings.CSRF_COOKIE_NAME, response.cookies)

    def test_a_signed_in_user_gets_the_page_too(self):
        """The console's router, not Django, redirects a signed-in user from the sign-in page."""
        response = self.client.get("/login/")
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_only_get(self):
        self.assertEqual(self.client.post("/login/").status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_index_html(self):
        self.assertEqual(console_index_html(), INDEX_HTML)


class TestConsoleAppSplash(SmarterTestBase):
    """
    Test that only a signed-in user receives the console's page with its splash screen.

    A visitor is on the way to a sign-in page, where the splash would only delay them. :meth:`setUp` writes a page with
    a splash element in a temporary ``STATIC_ROOT``.
    """

    def setUp(self):
        super().setUp()
        static_root = tempfile.TemporaryDirectory()
        self.addCleanup(static_root.cleanup)
        index_path = Path(static_root.name) / CONSOLE_INDEX_PATH
        index_path.parent.mkdir(parents=True)
        index_path.write_text(SPLASH_INDEX_HTML, encoding="utf-8")
        built = override_settings(STATIC_ROOT=static_root.name)
        built.enable()
        self.addCleanup(built.disable)

    def test_with_silent_splash(self):
        """The splash's element gets the class that hides it; a page without a splash is unchanged."""
        page = with_silent_splash(SPLASH_INDEX_HTML)
        self.assertIn('<div id="smarter-splash" class="smarter-splash-silent" role="status">', page)
        self.assertEqual(with_silent_splash(INDEX_HTML), INDEX_HTML)

    def test_a_visitor_gets_no_splash(self):
        """A visitor gets the page without its splash, on any path, because a sign-in page follows."""
        for path in ("/login/", "/register/"):
            with self.subTest(path=path):
                page = Client().get(path).content.decode()
                self.assertIn('class="smarter-splash-silent"', page)

    def test_a_signed_in_user_gets_the_splash(self):
        user = User.objects.create(username=f"test_console_splash_{self.hash_suffix}")
        self.addCleanup(user.delete)
        client = Client()
        client.force_login(user)
        page = client.get("/login/").content.decode()
        self.assertIn('<div id="smarter-splash" role="status">', page)
        self.assertNotIn("smarter-splash-silent", page)


class TestConsoleAppCspNonce(SmarterTestBase):
    """
    Test that the console's inline scripts and styles carry the nonce that the Content Security Policy names.

    The policy blocks an inline element without the request's nonce. :meth:`setUp` writes a page with inline scripts and
    styles in a temporary ``STATIC_ROOT``.
    """

    def setUp(self):
        super().setUp()
        static_root = tempfile.TemporaryDirectory()
        self.addCleanup(static_root.cleanup)
        index_path = Path(static_root.name) / CONSOLE_INDEX_PATH
        index_path.parent.mkdir(parents=True)
        index_path.write_text(INLINE_INDEX_HTML, encoding="utf-8")
        built = override_settings(STATIC_ROOT=static_root.name)
        built.enable()
        self.addCleanup(built.disable)

    def test_with_csp_nonce(self):
        """Each attribute-less inline element gets the nonce; scripts with a src keep their attributes."""
        page = with_csp_nonce(INLINE_INDEX_HTML, "abc123")
        self.assertEqual(page.count('<script nonce="abc123">'), 1)
        self.assertEqual(page.count('<style nonce="abc123">'), 1)
        self.assertIn('<script src="/jsi18n/">', page)

    def test_without_a_nonce(self):
        """Without the middleware there is no nonce, and the page is unchanged."""
        self.assertEqual(with_csp_nonce(INLINE_INDEX_HTML, None), INLINE_INDEX_HTML)

    def test_the_page_and_the_policy_share_the_nonce(self):
        """The report-only policy's script-src names the nonce that the page's inline script carries."""
        response = Client().get("/login/")
        policy = response["Content-Security-Policy-Report-Only"]
        match = re.search(r"'nonce-([^']+)'", policy)
        self.assertIsNotNone(match)
        assert match is not None
        nonce = match.group(1)
        self.assertIn(f'<script nonce="{nonce}">', response.content.decode())
        self.assertIn("object-src 'none'", policy)
        self.assertFalse(response.has_header("Content-Security-Policy"))


class TestConsoleAppNotBuilt(SmarterTestBase):
    """
    Test that the console's paths answer 503, with an explanation, when the console isn't built.

    The test sets ``STATIC_ROOT`` to a folder without the console's ``index.html``.
    """

    def test_not_built(self):
        with tempfile.TemporaryDirectory() as empty_static_root:
            with override_settings(STATIC_ROOT=empty_static_root):
                self.assertIsNone(console_index_html())
                response = Client().get("/login/")
        self.assertEqual(response.status_code, HTTPStatus.SERVICE_UNAVAILABLE)
        self.assertIn("hasn't been built", response.content.decode())


class TestConsoleAppOnTheCdn(SmarterTestBase):
    """
    Test which urls of the console's page point to the CDN, and from when.

    The page's scripts and styles move to ``STATIC_URL`` only once the build that they belong to is uploaded, because a
    deployment starts new pods before ``initialize_platform`` uploads it. The page's other urls stay on the platform.
    :meth:`built_page` writes a built page in a ``STATIC_ROOT``, and the functions that record and read the upload are
    patched.
    """

    def test_with_static_url(self):
        """Each src and href under /static/ moves to STATIC_URL; the page's other urls stay on the platform."""
        page = with_static_url(BUILT_HEAD, CDN_STATIC_URL)
        self.assertIn(f'href="{CDN_STATIC_URL}assets/css/style.bundle.css"', page)
        self.assertIn(f'src="{CDN_STATIC_URL}react/@smarter/console/assets/index-DlE53XQD.js"', page)
        self.assertIn(f'href="{CDN_STATIC_URL}react/@smarter/console/assets/hooks-GXK4GItp.js"', page)
        self.assertIn('src="/jsi18n/"', page)
        self.assertNotIn('"/static/', page)

    def test_the_manifest_stays_on_the_platform(self):
        """The web app manifest's link, /site.webmanifest, isn't under /static/, so it stays on the page's origin."""
        head = BUILT_HEAD + '<link rel="manifest" href="/site.webmanifest" />'
        page = with_static_url(head, CDN_STATIC_URL)
        self.assertIn('<link rel="manifest" href="/site.webmanifest" />', page)

    def test_with_the_default_static_url(self):
        """With the server's own /static/, the page is unchanged."""
        self.assertEqual(with_static_url(BUILT_HEAD, "/static/"), BUILT_HEAD)

    def built_page(self, static_root: str) -> None:
        """Write a built page, with BUILT_HEAD, into a STATIC_ROOT."""
        index_path = Path(static_root) / CONSOLE_INDEX_PATH
        index_path.parent.mkdir(parents=True)
        index_path.write_text(f"<!doctype html><html><head>{BUILT_HEAD}</head></html>", encoding="utf-8")

    def test_console_script(self):
        """The page's main script names its build."""
        self.assertEqual(console_script(BUILT_HEAD), "react/@smarter/console/assets/index-DlE53XQD.js")
        self.assertIsNone(console_script(INDEX_HTML))

    def test_the_page_uses_static_url_once_its_build_is_uploaded(self):
        """The console's page, as Django serves it, has STATIC_URL's urls once its build is on the CDN."""
        with tempfile.TemporaryDirectory() as static_root:
            self.built_page(static_root)
            with override_settings(STATIC_ROOT=static_root, STATIC_URL=CDN_STATIC_URL):
                with patch(f"{CONSOLE_APP}.is_uploaded", return_value=True) as uploaded:
                    response = Client().get("/login/")
        uploaded.assert_called_once_with("react/@smarter/console/assets/index-DlE53XQD.js")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        page = response.content.decode()
        self.assertIn(f'src="{CDN_STATIC_URL}react/@smarter/console/assets/index-DlE53XQD.js"', page)
        self.assertNotIn('"/static/', page)

    def test_the_server_serves_a_build_that_is_not_uploaded_yet(self):
        """A deployment's new pods start before initialize_platform uploads their build: they serve it themselves."""
        with tempfile.TemporaryDirectory() as static_root:
            self.built_page(static_root)
            with override_settings(STATIC_ROOT=static_root, STATIC_URL=CDN_STATIC_URL):
                with patch(f"{CONSOLE_APP}.is_uploaded", return_value=False):
                    response = Client().get("/login/")
        page = response.content.decode()
        self.assertIn('src="/static/react/@smarter/console/assets/index-DlE53XQD.js"', page)
        self.assertNotIn(CDN_STATIC_URL, page)

    def test_without_the_cdn_nothing_is_asked(self):
        """With the server's own ``/static/``, the page never checks whether its build is uploaded."""
        with patch(f"{CONSOLE_APP}.is_uploaded") as uploaded:
            self.assertFalse(console_on_cdn(BUILT_HEAD))
        uploaded.assert_not_called()
        with override_settings(STATIC_URL=CDN_STATIC_URL):
            self.assertFalse(console_on_cdn(INDEX_HTML))

    def test_mark_console_uploaded(self):
        """``initialize_platform`` records the built page's main script, after its upload."""
        with tempfile.TemporaryDirectory() as static_root:
            self.built_page(static_root)
            with override_settings(STATIC_ROOT=static_root):
                with patch(f"{CONSOLE_APP}.mark_uploaded") as mark:
                    script = mark_console_uploaded()
        self.assertEqual(script, "react/@smarter/console/assets/index-DlE53XQD.js")
        mark.assert_called_once_with(script)

    def test_mark_console_uploaded_without_a_build(self):
        """Without a built console, or one without a script, there is nothing to record."""
        with tempfile.TemporaryDirectory() as static_root:
            with override_settings(STATIC_ROOT=static_root), patch(f"{CONSOLE_APP}.mark_uploaded") as mark:
                self.assertIsNone(mark_console_uploaded())
                index_path = Path(static_root) / CONSOLE_INDEX_PATH
                index_path.parent.mkdir(parents=True)
                index_path.write_text(INDEX_HTML, encoding="utf-8")
                self.assertIsNone(mark_console_uploaded())
        mark.assert_not_called()
