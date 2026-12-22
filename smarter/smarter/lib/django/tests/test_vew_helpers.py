"""Test the views."""

from http import HTTPStatus
from unittest.mock import MagicMock, Mock, patch

from django.http import HttpResponse
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib.django import views


class TestViewHelpersBase(TestAccountMixin):
    """Base class for view helpers tests."""

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()

    def tearDown(self):
        del self.factory
        super().tearDown()


class TestRedirectAndExpireCache(TestViewHelpersBase):
    """Test the redirect_and_expire_cache function."""

    @patch("smarter.lib.django.views.redirect")
    def test_redirect_and_expire_cache(self, mock_redirect):
        # Use a real HttpResponse to test header logic
        response = HttpResponse()
        mock_redirect.return_value = response
        result = views.redirect_and_expire_cache("/foo/")
        self.assertEqual(result, response)
        self.assertEqual(result["Cache-Control"], "no-store, no-cache, must-revalidate, max-age=0")
        self.assertEqual(result["Pragma"], "no-cache")
        self.assertEqual(result["Expires"], "0")
        mock_redirect.assert_called_with("/foo/")


class TestSmarterView(TestViewHelpersBase):
    """Test the SmarterView class."""

    def setUp(self):
        super().setUp()
        self.view = views.SmarterView()

    def test_remove_comments(self):
        html = "<div><!-- comment -->content<!-- another --></div>"
        result = self.view.remove_comments(html)
        self.assertEqual(result, "<div>content</div>")

    def test_minify_html(self):
        html = "<div>   </div>"
        result = self.view.minify_html(html)
        expected_output = "<div></div>"
        self.assertEqual(result, expected_output)

    @patch("smarter.lib.django.views.render")
    @patch.object(views.SmarterView, "remove_comments")
    @patch.object(views.SmarterView, "minify_html")
    def test_render_clean_html(self, mock_minify_html, mock_remove_comments, mock_render):
        mock_response = MagicMock()
        mock_response.content = b"<div>html</div>"
        mock_response.charset = "utf-8"
        mock_render.return_value = mock_response
        mock_remove_comments.return_value = "<div>html</div>"
        mock_minify_html.return_value = "minified"
        result = self.view.render_clean_html(Mock(), "template.html", {"foo": "bar"})
        self.assertEqual(result, "minified")


class TestSmarterWebTxtView(TestViewHelpersBase):
    """Test the SmarterWebTxtView class."""

    @patch.object(views.SmarterWebTxtView, "render_clean_html")
    def test_get(self, mock_render_clean_html):
        mock_render_clean_html.return_value = "plain text"
        view = views.SmarterWebTxtView()
        request = Mock()
        view.template_path = "foo.txt"
        response = view.get(request)
        self.assertIsInstance(response, HttpResponse)
        self.assertEqual(response.content, b"plain text")
        self.assertEqual(response["Content-Type"], "text/plain")


class TestSmarterWebHtmlView(TestViewHelpersBase):
    """Test the SmarterWebHtmlView class."""

    @patch.object(views.SmarterWebHtmlView, "render_clean_html")
    def test_clean_http_response(self, mock_render_clean_html):
        mock_render_clean_html.return_value = "html"
        view = views.SmarterWebHtmlView()
        response = view.clean_http_response(Mock(), "foo.html")
        self.assertIsInstance(response, HttpResponse)
        self.assertEqual(response.content, b"html")
        self.assertEqual(response["Content-Type"], "text/html")

    @patch.object(views.SmarterWebHtmlView, "clean_http_response")
    def test_get(self, mock_clean_http_response):
        mock_clean_http_response.return_value = HttpResponse("ok")
        view = views.SmarterWebHtmlView()
        view.template_path = "foo.html"
        response = view.get(Mock())
        self.assertEqual(response.status_code, HTTPStatus.OK)

    @patch.object(views.SmarterWebHtmlView, "clean_http_response")
    def test_get_without_a_template(self, mock_clean_http_response):
        """A view without a template renders nothing, and answers GET with 405 (issue #963)."""
        view = views.SmarterWebHtmlView()
        request = self.factory.get("/")
        response = view.get(request)
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)
        mock_clean_http_response.assert_not_called()


class TestSmarterAuthenticatedNeverCachedWebView(TestViewHelpersBase):
    """Test the SmarterAuthenticatedNeverCachedWebView class."""

    def test_inheritance(self):
        self.assertTrue(issubclass(views.SmarterAuthenticatedNeverCachedWebView, views.SmarterAuthenticatedWebView))


class TestSmarterAdminWebView(TestViewHelpersBase):
    """Test the SmarterAdminWebView class."""

    def test_inheritance(self):
        self.assertTrue(issubclass(views.SmarterAdminWebView, views.SmarterAuthenticatedNeverCachedWebView))
