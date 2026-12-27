"""
Test SmarterRequestMixin with requests that are incomplete or malformed.

``test_request_url_probes`` reads every property of
:class:`smarter.apps.core.account.mixins.request.SmarterRequestMixin` for a table of well-formed urls. These tests cover
what a well-formed url never reaches: a url that names another account than the caller's, Bearer tokens, session keys in
the query string, request bodies that can't be read, and properties whose inputs (``parsed_url``, ``url``,
``url_path_parts``) are missing or malformed.
"""

import inspect
from collections.abc import Callable
from functools import cached_property
from typing import Optional
from unittest.mock import MagicMock, PropertyMock, patch
from urllib.parse import urlparse, urlsplit

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, RawPostDataException
from django.test import RequestFactory

from smarter.apps.core.account.mixins.request import (
    SmarterRequestMixin,
    cached_property_names,
)
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import required

from .mixins import TestAccountMixin

SESSION_KEY = "9913baee675fb6618519c478bd4805c4ff9eeaab710e4f127ba67bb1eb442126"
MODULE = "smarter.apps.core.account.mixins.request"


def uncached(name: str) -> Callable[[SmarterRequestMixin], object]:
    """Return the function of a cached property of SmarterRequestMixin, to evaluate it whatever the instance cached."""
    prop = inspect.getattr_static(SmarterRequestMixin, name)
    assert isinstance(prop, cached_property)
    return prop.func


class TestSmarterRequestBranches(TestAccountMixin):
    """
    Test that SmarterRequestMixin returns an empty value, rather than fail, for an unusual request.

    Without a request or a parsed url, each classification is False and each part of the url is None. An error is raised
    only for a url that can't be built, and for a new request of a different user. :meth:`request` builds a request for
    a url, :meth:`srm` a mixin with it, and :meth:`named_url` the url of a deployed LLMClient. Many tests patch one of
    the mixin's properties to produce a value that no request has.
    """

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()

    def request(self, url: str, user=None, **extra):
        parts = urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        request = self.factory.get(path, HTTP_HOST=parts.netloc, **extra)
        request.user = user or self.admin_user
        return request

    def srm(self, url: str, **kwargs) -> SmarterRequestMixin:
        return SmarterRequestMixin(self.request(url, **kwargs))

    def named_url(self, account_number: str) -> str:
        return f"http://example.{account_number}.{smarter_settings.environment_api_domain}/config/"

    # -------------------------------------------------------------------------
    # account numbers in named urls
    # -------------------------------------------------------------------------
    def test_named_url_for_another_account_keeps_the_callers_account(self):
        """A deployed LLMClient's host is public: a caller signed in to another account keeps its own account."""
        with patch.object(
            SmarterRequestMixin, "url_account_number", new_callable=PropertyMock, return_value="9999-8888-7777"
        ):
            srm = SmarterRequestMixin(self.request(self.named_url("9999-8888-7777")), account=self.account)
        self.assertEqual(srm.account, self.account)

    def test_named_url_lazy_loads_account_and_user(self):
        """A named url's account, and its admin, are loaded from the url's account number."""
        with patch.object(
            SmarterRequestMixin,
            "url_account_number",
            new_callable=PropertyMock,
            return_value=self.account.account_number,
        ):
            srm = self.srm(
                self.named_url(required(self.account.account_number, "account_number")), user=AnonymousUser()
            )
            srm.account = None
            self.assertTrue(uncached("is_llmclient_named_url")(srm))
            self.assertEqual(srm.account, self.account)
            srm.account = None
            srm.eval_llmclient_url()
            self.assertEqual(srm.account, self.account)
            self.assertIsNotNone(srm.user)

    def test_named_url_account_number_from_the_url(self):
        """Without patching, a named url's account number is read from the url, and loads its account."""
        srm = self.srm(self.named_url(required(self.account.account_number, "account_number")), user=AnonymousUser())
        self.assertEqual(srm.url_account_number, self.account.account_number)
        self.assertEqual(srm.account, self.account)

    def test_cached_url_account_number(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        srm._url_account_number = self.account.account_number
        self.assertEqual(srm.url_account_number, self.account.account_number)

    # -------------------------------------------------------------------------
    # the request setter and the request-less instance
    # -------------------------------------------------------------------------
    def test_unbuildable_url_raises(self):
        with patch(f"{MODULE}.base.smarter_build_absolute_uri", return_value=None):
            with self.assertRaises(SmarterValueError):
                self.srm("http://localhost:9357/dashboard/")

    def test_user_mismatch_raises(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        with self.assertRaises(SmarterValueError):
            srm.smarter_request = self.request("http://localhost:9357/dashboard/", user=self.non_admin_user)

    def test_no_request(self):
        """Without a request, every property that is read from it returns its empty value."""
        srm = SmarterRequestMixin(None)
        self.assertIsNone(srm.url)
        self.assertEqual(srm.params.dict(), {})
        self.assertIsNone(srm.url_account_number)
        self.assertIsNone(srm.subdomain)
        self.assertIsNone(srm.domain)
        self.assertFalse(srm.srm_ready)
        srm.log_ready_status()

    def test_url_from_a_string(self):
        """A string _url is urlified, and its query string and fragment are dropped."""
        srm = self.srm("http://localhost:9357/dashboard/")
        srm._url = "http://localhost:9357/dashboard/?a=1#top"  # type: ignore[assignment]  # a string, which url urlifies
        self.assertEqual(srm.url, "http://localhost:9357/dashboard/")

    def test_url_from_an_invalid_string(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        srm._url = "not a url"  # type: ignore[assignment]  # a string, which url urlifies
        with patch(f"{MODULE}.url.SmarterValidator.urlify", side_effect=SmarterValueError("invalid")):
            self.assertIsNone(srm.url)

    def test_url_before_initialization(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        srm._url = None
        self.assertIsNone(srm.url)

    def test_params_without_meta(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        srm._smarter_request = object()  # type: ignore[assignment]  # a request without META, deliberately
        self.assertEqual(srm.params.dict(), {})

    def test_set_is_internal_api_request_rejects_non_requests(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        with self.assertRaises(SmarterValueError):
            srm.set_is_internal_api_request("not a request")  # type: ignore[arg-type]  # a wrong type, to test that it is refused
        request = srm.set_is_internal_api_request(HttpRequest())
        self.assertTrue(srm.is_internal_api_request(request))

    # -------------------------------------------------------------------------
    # authorization headers and session keys
    # -------------------------------------------------------------------------
    def test_bearer_token(self):
        srm = self.srm("http://localhost:9357/dashboard/", HTTP_AUTHORIZATION="Bearer abc123")
        self.assertEqual(srm.api_token, b"abc123")

    def test_session_key_from_query_string(self):
        url = f"http://localhost:9357/workbench/example/config/?{SMARTER_CHAT_SESSION_KEY_NAME}={SESSION_KEY}/"
        srm = self.srm(url)
        self.assertEqual(srm.find_session_key(), SESSION_KEY)
        srm._session_key = SESSION_KEY
        self.assertEqual(srm.session_key, SESSION_KEY)

    # -------------------------------------------------------------------------
    # the request body
    # -------------------------------------------------------------------------
    def test_cached_data_is_returned(self):
        srm = self.srm("http://localhost:9357/api/v1/cli/apply/")
        srm._data = {"cached": True}
        self.assertEqual(srm.data, {"cached": True})

    def test_unreadable_body(self):
        """A body that was already consumed, or isn't text, is parsed to nothing."""
        srm = self.srm("http://localhost:9357/api/v1/cli/apply/")
        with patch.object(HttpRequest, "body", new_callable=PropertyMock, side_effect=RawPostDataException()):
            self.assertFalse(srm.data)

    def test_undecodable_body(self):
        srm = self.srm("http://localhost:9357/api/v1/cli/apply/")
        with patch.object(HttpRequest, "body", new_callable=PropertyMock, return_value=b"\xff\xfe\xfa"):
            self.assertFalse(srm.data)

    def test_non_text_body(self):
        srm = self.srm("http://localhost:9357/api/v1/cli/apply/")
        with patch.object(HttpRequest, "body", new_callable=PropertyMock, return_value=12345):
            self.assertFalse(srm.data)

    # -------------------------------------------------------------------------
    # classification with missing or malformed url parts
    # -------------------------------------------------------------------------
    def test_path_parts_from_bytes(self):
        srm = self.srm("http://localhost:9357/a/b/")
        with patch.object(
            SmarterRequestMixin,
            "parsed_url",
            new_callable=PropertyMock,
            return_value=urlparse(b"http://localhost:9357/a/b/"),
        ):
            self.assertEqual(srm.url_path_parts, ["a", "b"])

    def test_missing_parsed_url(self):
        """Every classification is False, and every url part is None, without a parsed url."""
        srm = self.srm("http://localhost:9357/dashboard/")
        with patch.object(SmarterRequestMixin, "parsed_url", new_callable=PropertyMock, return_value=None):
            self.assertFalse(uncached("qualified_request")(srm))
            self.assertFalse(srm.is_environment_root_domain)
            self.assertIsNone(srm.domain)
            self.assertIsNone(srm.path)
        with patch.object(SmarterRequestMixin, "qualified_request", new_callable=PropertyMock, return_value=True):
            with patch.object(SmarterRequestMixin, "parsed_url", new_callable=PropertyMock, return_value=None):
                self.assertFalse(uncached("is_llmclient_smarter_api_url")(srm))
                self.assertFalse(uncached("is_llmclient_sandbox_url")(srm))

    def test_missing_url(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        with patch.object(SmarterRequestMixin, "url", new_callable=PropertyMock, return_value=None):
            self.assertFalse(srm.is_smarter_api)
            self.assertFalse(srm.is_default_domain)
            self.assertIsNone(srm.root_domain)
            self.assertIsNone(srm.subdomain)
            with patch.object(SmarterRequestMixin, "qualified_request", new_callable=PropertyMock, return_value=True):
                self.assertFalse(uncached("is_llmclient_named_url")(srm))

    def test_unextractable_root_domain(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        with patch.object(SmarterRequestMixin, "url", new_callable=PropertyMock, return_value="http://123/"):
            with patch(f"{MODULE}.url.extract_domain", return_value=MagicMock(domain="", suffix="")):
                self.assertIsNone(srm.root_domain)

    def test_root_domain_needs_no_network(self):
        """The public suffix list is tldextract's own snapshot: nothing is downloaded from publicsuffix.org (#1085)."""
        srm = self.srm("http://localhost:9357/dashboard/")
        url = "https://hr.3141-5926-5359.alpha.api.example.co.uk/llm-client/"
        with patch("socket.socket", side_effect=AssertionError("no network")):
            with patch.object(SmarterRequestMixin, "url", new_callable=PropertyMock, return_value=url):
                self.assertEqual(uncached("root_domain")(srm), "example.co.uk")
                self.assertEqual(uncached("subdomain")(srm), "hr.3141-5926-5359.alpha.api")

    def test_amnesty_url_is_not_qualified(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        with patch.object(
            SmarterRequestMixin, "amnesty_urls", new_callable=PropertyMock, return_value=["/dashboard/"], create=True
        ):
            self.assertFalse(uncached("qualified_request")(srm))

    def test_cached_property_names(self):
        """A subclass's cached properties are found along with the mixin's, and each class is inspected once."""

        class Child(SmarterRequestMixin):
            """
            Subclass SmarterRequestMixin with a cached property of its own.

            The test expects ``child_value`` among the names of the class's cached properties.
            """

            @cached_property
            def child_value(self):
                return 1

        names = cached_property_names(Child)
        self.assertIn("child_value", names)
        self.assertIn("qualified_request", names)
        self.assertIn("is_llmclient", names)
        self.assertNotIn("url", names)
        self.assertIs(cached_property_names(Child), names)

    def test_new_request_clears_cached_properties(self):
        """Setting a new request clears the values that were cached for the previous one."""
        srm = self.srm("http://localhost:9357/admin/")
        self.assertFalse(srm.qualified_request)
        srm.smarter_request = self.request("http://localhost:9357/dashboard/")
        self.assertTrue(srm.qualified_request)

    def test_static_file_is_not_qualified(self):
        srm = self.srm("http://localhost:9357/static/app.js")
        self.assertFalse(srm.qualified_request)

    def test_empty_path(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        with patch.object(
            SmarterRequestMixin, "parsed_url", new_callable=PropertyMock, return_value=urlparse("http://localhost")
        ):
            self.assertEqual(srm.path, "/")

    def test_malformed_url_path_parts(self):
        """``is_config``, ``is_dashboard`` and ``is_workbench`` are False if the path's parts are missing or empty."""
        srm = self.srm("http://localhost:9357/dashboard/")
        with patch.object(SmarterRequestMixin, "is_llmclient", new_callable=PropertyMock, return_value=True):
            missing_parts: tuple[Optional[list[str]], ...] = (None, [])
            for parts in missing_parts:
                with self.subTest(parts=parts):
                    with patch.object(
                        SmarterRequestMixin, "url_path_parts", new_callable=PropertyMock, return_value=parts
                    ):
                        self.assertFalse(uncached("is_config")(srm))
                        self.assertFalse(uncached("is_dashboard")(srm))
                        self.assertFalse(uncached("is_workbench")(srm))

    def test_dashboard_and_workbench_outside_their_paths(self):
        """A url whose last part is 'dashboard' or 'workbench' must also contain that path."""
        srm = self.srm("http://localhost:9357/x/")
        for name in ("dashboard", "workbench"):
            with self.subTest(name=name):
                with patch.object(
                    SmarterRequestMixin, "url_path_parts", new_callable=PropertyMock, return_value=["x", name]
                ):
                    self.assertFalse(getattr(SmarterRequestMixin, f"is_{name}").func(srm))

    def test_sandbox_url_shapes(self):
        """Hashed-id workbench urls that aren't workbench/llm-clients/<id>/<page> aren't sandbox urls."""
        srm = self.srm("http://localhost:9357/x/")
        domain = smarter_settings.environment_platform_domain
        cases = [
            ["other", "llm-clients", "abc", "prompt"],
            ["workbench", "other", "abc", "prompt"],
            ["workbench", "llm-clients", "abc", "other"],
            ["workbench", "llm-clients", "abc", "config"],
        ]
        for parts in cases:
            with self.subTest(parts=parts):
                with (
                    patch.object(
                        SmarterRequestMixin, "qualified_request", new_callable=PropertyMock, return_value=True
                    ),
                    patch.object(SmarterRequestMixin, "url_path_parts", new_callable=PropertyMock, return_value=parts),
                    patch.object(
                        SmarterRequestMixin,
                        "parsed_url",
                        new_callable=PropertyMock,
                        return_value=urlparse(f"http://{domain}/{'/'.join(parts)}/"),
                    ),
                    patch(f"{MODULE}.routes.TimestampedModel.find_hash", return_value="abc"),
                ):
                    expected = parts[-1] == "config"
                    self.assertEqual(uncached("is_llmclient_sandbox_url")(srm), expected)

    def test_hyphenated_llmclient_names(self):
        """A hyphenated llmclient name in a named or cli url is truncated at the first hyphen."""
        srm = self.srm(f"http://my-bot.{self.account.account_number}.{smarter_settings.environment_api_domain}/")
        self.assertEqual(srm.smarter_request_llmclient_name, "my")
        srm = self.srm("http://localhost:9357/api/v1/cli/prompt/my-bot/")
        self.assertEqual(srm.smarter_request_llmclient_name, "my")

    def test_srm_ready_with_malformed_url(self):
        srm = self.srm("http://localhost:9357/dashboard/")
        srm._srm_ready = False
        with patch.object(SmarterRequestMixin, "parsed_url", new_callable=PropertyMock, return_value="not parsed"):
            self.assertFalse(srm.srm_ready)
        with patch.object(SmarterRequestMixin, "url", new_callable=PropertyMock, return_value=None):
            self.assertFalse(srm.srm_ready)
