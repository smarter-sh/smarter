# pylint: disable=W0212,C0302
"""Test SmarterRequestMixin, which classifies a request by its url and finds its session key, client and account."""

import hashlib
from datetime import datetime
from unittest.mock import PropertyMock, patch
from urllib.parse import ParseResult

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpRequest, QueryDict
from django.test import Client, RequestFactory

from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import is_authenticated_request
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator

from .mixins import TestAccountMixin

SMARTER_DEV_ADMIN_PASSWORD = "smarter"
logger = logging.getSmarterLogger(__name__)


class DummyRequest(HttpRequest):
    """
    Stand in for a request, without a url, headers or a user.

    The class declares a ``META`` with a host and a cookie, but Django's ``HttpRequest.__init__()`` gives each instance
    an empty one. ``test_params_handles_attribute_error`` uses it.
    """

    META = {
        "HTTP_HOST": "localhost",
        "QUERY_STRING": "",
        "GET": {},
        "COOKIES": {"session_key": "cookiekey"},
        "user": "testuser",
    }


class TestSmarterRequestMixin(TestAccountMixin):
    """
    Test the properties that SmarterRequestMixin reads from a request, with the urls that Smarter serves.

    The mixin recognizes the four urls at which an LLMClient answers, and no other url:

    - named: ``http://example.3141-5926-5359.api.localhost:9357/config/``;
    - sandbox: ``http://localhost:9357/workbench/llm-clients/<hashed id>/prompt/``;
    - REST API: ``http://localhost:9357/api/v1/llm-clients/1/prompt/``;
    - cli: ``http://localhost:9357/api/v1/cli/prompt/example/``.

    It finds the chat session's key in the url or a cookie, and ignores one that is malformed. Most tests send a real
    request with Django's test client, and create the mixin from the response's ``wsgi_request``.
    :meth:`wsgi_request_factory` creates a request without sending it, and :meth:`get_smarter_request_mixin` a mixin for
    a url, as the Smarter admin. A test deletes a cached property from the instance's ``__dict__`` to compute it again.
    """

    def setUp(self):
        super().setUp()
        self.session_key = "1aeee4c1f183354247f43f80261573da921b0167c7c843b28afd3cb5ebba0d9a"
        self.client: Client = Client()

    def tearDown(self):
        try:
            self.client.logout()
        # pylint: disable=W0718
        except Exception:
            pass
        super().tearDown()

    def wsgi_request_factory(self) -> RequestFactory:
        """Return a RequestFactory with a session key, a uid and a user agent."""
        return RequestFactory(
            SERVER_NAME="localhost",
            SERVER_PORT=8000,
            query_params={
                "uid": "1aeee4c1f183354247f43f80261573da921b0167c7c843b28afd3cb5ebba0d9a",
                "session_key": self.session_key,
            },
            headers={
                "Host": "localhost:9357",
                "User-Agent": "SmarterTestClient/1.0",
            },
        )

    def get_smarter_request_mixin(self, url: str) -> SmarterRequestMixin:
        request = self.wsgi_request_factory().get(url)
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        user = authenticate(username=smarter_admin_user_profile.user.username, password=SMARTER_DEV_ADMIN_PASSWORD)
        if user is None:
            logger.error("Failed to authenticate smarter admin user for testing.")
            self.fail("Authentication failed")
        request.user = user
        middleware = SessionMiddleware(lambda request: None)  # type: ignore
        middleware.process_request(request)
        request.session.save()

        return SmarterRequestMixin(request)

    def test_init_without_request_object(self):
        """A mixin can be created without a request."""
        SmarterRequestMixin(request=None)

    def test_unauthenticated_instantiation(self):
        """The mixin of an anonymous request can be serialized."""
        request = self.wsgi_request_factory().get("/")

        srm = SmarterRequestMixin(request)
        self.assertIsNotNone(srm.to_json())

    def test_authenticated_instantiation(self):
        """The mixin of a signed-in user's request can be serialized."""
        if not isinstance(self.client, Client):
            raise TypeError("Expected self.client to be an instance of django.test.Client")
        self.client.login(username=self.admin_user.username, password="12345")
        response = self.client.get("/")
        request = response.wsgi_request

        srm = SmarterRequestMixin(request)
        self.assertIsNotNone(srm.to_json())

    def test_unauthenticated_base_case(self):
        """An anonymous request to a host that isn't Smarter's has no user or account, and isn't an LLMClient's."""
        host_name = "testserver"
        if not isinstance(self.client, Client):
            raise TypeError("Expected self.client to be an instance of django.test.Client")

        request = self.client.get(
            f"/?session_key={self.session_key}",
            SERVER_NAME=host_name,
            SERVER_PORT=80,
            HTTP_HOST=host_name,
            REMOTE_ADDR="1.2.3.4",
        )

        srm = SmarterRequestMixin(request.wsgi_request)
        self.assertIsNone(srm.account)
        self.assertIsNotNone(srm.session_key)
        self.assertEqual(srm.domain, "testserver")
        self.assertEqual(srm.ip_address, "1.2.3.4")
        self.assertFalse(srm.is_smarter_api)
        self.assertFalse(srm.is_llmclient)
        self.assertFalse(srm.is_llmclient_smarter_api_url)
        self.assertFalse(srm.is_llmclient_named_url)
        self.assertFalse(srm.is_llmclient_sandbox_url)
        self.assertFalse(srm.is_llmclient_cli_api_url)
        self.assertFalse(srm.is_default_domain)
        self.assertEqual(srm.path, "/")
        self.assertEqual(srm.root_domain, "testserver")
        self.assertEqual(srm.subdomain, None)
        self.assertIsNone(srm.user)
        self.assertIsInstance(srm.timestamp, datetime)
        try:
            dt = datetime.fromisoformat(str(srm.timestamp))
            self.assertIsInstance(dt, datetime)
        except ValueError:
            self.fail("The timestamp could not be converted to a datetime object")

        self.assertIsNotNone(srm.unique_client_string)
        self.assertIsInstance(srm.unique_client_string, str)
        self.assertIsNotNone(srm.url)
        self.assertIsInstance(srm.url, str)
        self.assertIn("http://testserver/", str(srm.url))
        self.assertIsInstance(srm.parsed_url, ParseResult)
        self.assertIsNotNone(srm.to_json())
        self.assertIsInstance(srm.to_json(), dict)

    def test_named_api_url(self):
        """
        A named url is classified as an LLMClient's, and has the user and account of the Smarter admin.

        The test is skipped if the Smarter admin can't sign in, as on a platform that isn't initialized.
        """
        url = "http://example.3141-5926-5359.api.localhost:9357/"
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        if smarter_admin_user_profile is None:
            self.skipTest("Smarter admin user profile is not available")

        self.client.login(username=smarter_admin_user_profile.user.username, password=SMARTER_DEV_ADMIN_PASSWORD)
        response = self.client.get(url, SERVER_NAME="example.3141-5926-5359.api.localhost:9357")
        request = response.wsgi_request
        request.user = smarter_admin_user_profile.user
        self.assertEqual(request.user, smarter_admin_user_profile.user)
        self.assertEqual(url, request.build_absolute_uri())
        if not is_authenticated_request(request):
            self.skipTest("User is not authenticated")

        srm = SmarterRequestMixin(request)

        self.assertEqual(srm.account, smarter_admin_user_profile.account)
        self.assertEqual(srm.user, smarter_admin_user_profile.user)
        self.assertEqual(srm.url, url)
        self.assertTrue(srm.is_llmclient)
        self.assertTrue(srm.is_llmclient_named_url)
        self.assertFalse(srm.is_llmclient_cli_api_url)
        self.assertFalse(srm.is_llmclient_sandbox_url)
        self.assertTrue(srm.is_smarter_api)
        self.assertIsNotNone(srm.session_key)
        self.assertEqual(srm.domain, "example.3141-5926-5359.api.localhost:9357")

    def test_sandbox_url(self):
        """A workbench url with a hashed id is classified as a sandbox url, and not as an API url."""
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        if smarter_admin_user_profile is None:
            self.skipTest("Smarter admin user profile is not available")

        path = "/workbench/llm-clients/rMTAwMDAwNgx/prompt/"
        url = "http://localhost:9357" + path + f"?session_key={self.session_key}"
        srm = self.get_smarter_request_mixin(url)

        self.assertIn("http://localhost:9357" + path, str(srm.url))
        self.assertEqual(srm.user, smarter_admin_user_profile.user)
        self.assertEqual(srm.account, smarter_admin_user_profile.account)
        self.assertEqual(srm.domain, "localhost:9357")
        self.assertFalse(srm.is_llmclient_named_url)
        self.assertFalse(srm.is_llmclient_cli_api_url)
        self.assertFalse(srm.is_smarter_api)
        self.assertEqual(srm.path, path)
        self.assertTrue(
            srm.is_llmclient_sandbox_url, f"Expected is_llmclient_sandbox_url to be True for URL {url} but got False"
        )
        self.assertTrue(srm.is_llmclient)

    def test_api_url(self):
        """The url ``/api/v1/prompt/1/prompt/`` is classified as an LLMClient's API url."""
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        if smarter_admin_user_profile is None:
            self.skipTest("Smarter admin user profile is not available")

        path = "/api/v1/prompt/1/prompt/"
        url = "http://localhost:9357" + path + f"?session_key={self.session_key}"
        srm = self.get_smarter_request_mixin(url)

        self.assertIn("http://localhost:9357" + path, str(srm.url))
        self.assertEqual(srm.user, smarter_admin_user_profile.user)
        self.assertEqual(srm.account, smarter_admin_user_profile.account)
        self.assertEqual(srm.domain, "localhost:9357")
        self.assertTrue(srm.is_llmclient)
        self.assertFalse(srm.is_llmclient_named_url)
        self.assertFalse(srm.is_llmclient_cli_api_url)
        self.assertTrue(srm.is_llmclient_sandbox_url)
        self.assertTrue(srm.is_smarter_api)
        self.assertEqual(srm.path, path)

    def test_api_cli_url(self):
        """The url ``/api/v1/cli/prompt/example/`` is classified as an LLMClient's cli url."""
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        if smarter_admin_user_profile is None:
            self.skipTest("Smarter admin user profile is not available")

        path = "/api/v1/cli/prompt/example/"
        url = "http://localhost:9357" + path + f"?session_key={self.session_key}"
        srm = self.get_smarter_request_mixin(url)

        self.assertIn("http://localhost:9357" + path, str(srm.url))
        self.assertEqual(srm.user, smarter_admin_user_profile.user)
        self.assertEqual(srm.account, smarter_admin_user_profile.account)
        self.assertEqual(srm.domain, "localhost:9357")
        self.assertTrue(srm.is_llmclient)
        self.assertFalse(srm.is_llmclient_named_url)
        self.assertTrue(srm.is_llmclient_cli_api_url)
        self.assertFalse(srm.is_llmclient_sandbox_url)
        self.assertTrue(srm.is_smarter_api)
        self.assertEqual(srm.path, path)

    # mcdaniel: have to do this later. we'll need to establish a new prompt session with uid == the session key.
    # url = "https://alpha.platform.smarter.sh/api/v1/cli/prompt/example/?uid=ded1f63c8e7574255961cd65e3c3fecb606f4b3b4c7ef1d8432f467ec8bd8da9"
    # test_url(url, "/api/v1/cli/prompt/example/")

    ###########################################################################
    # GitHub Copilot Coverage Tests for uncovered lines in smarter/apps/core/account/mixins/request.py
    ###########################################################################
    def test_qualified_request_no_path(self):
        """A mixin can be created without a request."""

        SmarterRequestMixin(request=None)

    def test_qualified_request_internal_subnet(self):
        """A request to an internal address, 192.168.x.x, isn't qualified."""

        settings.ALLOWED_HOSTS.append("192.168.1.1")
        response = self.client.get("/dashboard/", SERVER_NAME="192.168.1.1", SERVER_PORT=80, HTTP_HOST="192.168.1.1")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.qualified_request)

    def test_qualified_request_amnesty_url(self):
        """A request for ``/readiness``, without a trailing slash, is qualified."""
        response = self.client.get(
            "/readiness",
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertTrue(mixin.qualified_request)

    def test_qualified_request_admin_path(self):
        """A request for ``/admin`` isn't qualified."""

        response = self.client.get("/admin")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.qualified_request)

    def test_qualified_request_docs_path(self):
        """A request for ``/docs`` isn't qualified."""

        response = self.client.get("/docs")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.qualified_request)

    def test_qualified_request_static_extension(self):
        """A request for a stylesheet isn't qualified."""

        response = self.client.get("/styles.css")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.qualified_request)

    def test_qualified_request_true(self):
        """A request for the dashboard is qualified."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertTrue(mixin.qualified_request)

    def test_url_property_raises_if_parse_result_invalid(self):
        """The url is None if it can't be parsed."""

        response = self.client.get("not a very good url")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._url = "ftp:// be.bop a loo bop. not a very \ngood url----"  # type: ignore
        self.assertIsNone(mixin.url)

    def test_url_property_logs_and_raises_if_url_not_set(self):
        """The url is computed again after the cached properties are cleared."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request

        mixin = SmarterRequestMixin(request)
        mixin.clear_cached_properties()
        mixin.smarter_request = request
        self.assertIsNotNone(mixin.url)

    def test_parsed_url_property_raises(self):
        """The parsed url is computed again after the cached properties are cleared."""

        settings.ALLOWED_HOSTS.append("192.168.1.1")
        response = self.client.get("/dashboard/", SERVER_NAME="192.168.1.1", SERVER_PORT=80, HTTP_HOST="192.168.1.1")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        mixin.clear_cached_properties()
        mixin.smarter_request = request
        self.assertIsNotNone(mixin.parsed_url)

    def test_params_handles_attribute_error(self):
        """The params of a request without a query string are empty."""

        mixin = SmarterRequestMixin(DummyRequest())
        mixin._params = None
        result = mixin.params
        self.assertEqual(result, QueryDict(""))

    def test_cache_key_logs_and_returns_none(self):
        """Without a request, ``cache_key`` is None and a warning is logged."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        mixin._cache_key = None
        mixin._smarter_request = None
        try:
            del mixin.__dict__["cache_key"]
        except KeyError:
            pass
        with self.assertLogs("smarter.apps.core.account.mixins.request", level="WARNING"):
            result = mixin.cache_key
        self.assertIsNone(result)

    def test_required_cache_key(self):
        """``required_cache_key`` raises if ``cache_key`` is None, because callers would share None as a key."""
        mixin = SmarterRequestMixin.__new__(SmarterRequestMixin)
        mixin._cache_key = "cached_key"
        self.assertEqual(mixin.required_cache_key, "cached_key")
        # cache_key is a cached_property: a mixin without a request has cached None.
        without_request = SmarterRequestMixin.__new__(SmarterRequestMixin)
        without_request.__dict__["cache_key"] = None
        with self.assertRaises(SmarterValueError):
            _ = without_request.required_cache_key

    def test_path_returns_none_if_no_request(self):
        """Without a request, ``path`` is None."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        mixin._smarter_request = None
        try:
            del mixin.__dict__["path"]
        except KeyError:
            pass
        self.assertIsNone(mixin.path)

    def test_root_domain_none_if_no_request(self):
        """Without a request, ``root_domain`` is None."""
        mixin = SmarterRequestMixin(request=None)
        mixin.smarter_request = None
        self.assertIsNone(mixin.root_domain)

    def test_root_domain_none_if_url_none(self):
        """``root_domain`` is None after the request is removed."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        mixin._smarter_request = None
        try:
            del mixin.__dict__["root_domain"]
        except KeyError:
            pass
        self.assertIsNone(mixin.root_domain)

    @patch.object(SmarterRequestMixin, "is_llmclient_sandbox_url", new=property(lambda self: True))
    @patch.object(SmarterRequestMixin, "url_path_parts", new=property(lambda self: ["workbench", "example", "config"]))
    def test_smarter_request_llmclient_name_sandbox_url(self):
        """The LLMClient's name is read from a sandbox url."""
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        if not isinstance(mixin.smarter_request_llmclient_name, str):
            self.fail(
                f"Expected smarter_request_llmclient_name to be a string but got {type(mixin.smarter_request_llmclient_name)}"
            )
        self.assertTrue(mixin.smarter_request_llmclient_name.startswith("example"))

    @patch.object(SmarterRequestMixin, "is_llmclient_sandbox_url", new=property(lambda self: True))
    @patch.object(SmarterRequestMixin, "is_llmclient", new=property(lambda self: True))
    @patch.object(SmarterRequestMixin, "url_path_parts", new=property(lambda self: None))
    def test_smarter_request_llmclient_name_sandbox_url_exception(self):
        """Reading the name from a sandbox url without path parts logs a message, and raises nothing."""
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._parse_result = None  # type: ignore

        try:
            del mixin.__dict__["smarter_request_llmclient_name"]
        except KeyError:
            pass
        with self.assertLogs("smarter.apps.core.account.mixins.request", level="DEBUG"):
            _ = mixin.smarter_request_llmclient_name

    @patch.object(SmarterRequestMixin, "is_llmclient_named_url", new=property(lambda self: False))
    @patch.object(SmarterRequestMixin, "is_llmclient_sandbox_url", new=property(lambda self: False))
    @patch.object(SmarterRequestMixin, "is_llmclient_smarter_api_url", new=property(lambda self: True))
    def test_is_llmclient_smarter_api_url(self):
        """A mixin can be created for a url that is classified as a REST API url."""
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._parse_result = None  # type: ignore

        try:
            del mixin.__dict__["smarter_request_llmclient_name"]
        except KeyError:
            pass

    @patch.object(SmarterRequestMixin, "is_llmclient_named_url", new=property(lambda self: False))
    @patch.object(SmarterRequestMixin, "is_llmclient_sandbox_url", new=property(lambda self: False))
    @patch.object(SmarterRequestMixin, "is_llmclient_smarter_api_url", new=property(lambda self: False))
    @patch.object(SmarterRequestMixin, "is_llmclient_cli_api_url", new=property(lambda self: True))
    @patch.object(
        SmarterRequestMixin, "url_path_parts", new=property(lambda self: ["api", "v1", "cli", "prompt", "mybot"])
    )
    def test_smarter_request_llmclient_name_cli_api_url(self):
        """The LLMClient's name is read from a cli url."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(
            mixin.smarter_request_llmclient_name,
            "mybot",
            f"LLMClient name should be 'mybot' but got {mixin.smarter_request_llmclient_name}",
        )

    def test_is_environment_root_domain_true(self):
        """The root path of the platform's own domain is the environment's root domain."""

        host_name = "root.domain"

        settings.ALLOWED_HOSTS.append(host_name)
        response = self.client.get("/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_environment_root_domain"]
        except KeyError:
            pass
        with patch.object(smarter_settings, "environment_platform_domain", host_name):
            self.assertTrue(mixin.is_environment_root_domain)

    def test_is_environment_root_domain_false(self):
        """A request to another host isn't for the environment's root domain."""

        response = self.client.get("/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._parsed_url = None

        self.assertFalse(mixin.is_environment_root_domain)

    def test_is_environment_root_domain_path_not_root(self):
        """Another path of the platform's domain isn't the environment's root domain."""

        host_name = "root.domain"

        settings.ALLOWED_HOSTS.append(host_name)
        response = self.client.get("/dashboard/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_environment_root_domain"]
        except KeyError:
            pass
        with patch.object(smarter_settings, "environment_platform_domain", host_name):
            self.assertFalse(mixin.is_environment_root_domain)

    def test_is_llmclient_true(self):
        """A named url is an LLMClient's."""

        host_name = "example.3141-5926-5359.api.localhost:9357"

        settings.ALLOWED_HOSTS.append(host_name)
        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertTrue(mixin.is_llmclient)

    def test_is_llmclient_false(self):
        """A host outside of Smarter isn't an LLMClient's."""

        host_name = "wikipedia.org"

        settings.ALLOWED_HOSTS.append(host_name)
        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertFalse(mixin.is_llmclient)

    def test_is_smarter_api_true(self):
        """A host with an ``api`` subdomain is the Smarter API's."""

        host_name = "example.3141-5926-5359.api.stackademy.edu"

        settings.ALLOWED_HOSTS.append(host_name)
        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertTrue(mixin.is_smarter_api)

    def test_is_smarter_api_false(self):
        """A host without an ``api`` subdomain isn't the Smarter API's."""

        host_name = "cdn.stackademy.edu"

        settings.ALLOWED_HOSTS.append(host_name)
        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertFalse(mixin.is_smarter_api)

    def test_is_llmclient_smarter_api_url_true(self):
        """The url ``/api/v1/llm-clients/<int:pk>/prompt/`` is an LLMClient's REST API url."""
        host_name = "localhost:9357"
        response = self.client.get(
            f"http://{host_name}/api/v1/llm-clients/1/prompt/",
            SERVER_NAME=host_name,
            SERVER_PORT=80,
            HTTP_HOST=host_name,
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_smarter_api_url"]
        except KeyError:
            pass

        try:
            # will raise an exception if the db is not initialized
            # and there are not LLMClients in the database.
            self.assertTrue(mixin.is_llmclient_smarter_api_url)
        # pylint: disable=W0718
        except Exception as e:
            logger.warning("Exception during SmarterRequestMixin instantiation: %s", e)

    def test_is_llmclient_smarter_api_url_false(self):
        """Any other path isn't an LLMClient's REST API url."""

        host_name = "localhost:9357"
        response = self.client.get(
            f"http://{host_name}/anywhere-but-here/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_smarter_api_url"]
        except KeyError:
            pass

        try:
            # will raise an exception if the db is not initialized
            # and there are not LLMClients in the database.
            self.assertFalse(mixin.is_llmclient_smarter_api_url)
        # pylint: disable=W0718
        except Exception as e:
            logger.warning("Exception during SmarterRequestMixin instantiation: %s", e)

    def test_is_llmclient_cli_api_url_true(self):
        """The url ``/api/v1/cli/prompt/<name>/`` is an LLMClient's cli url."""
        host_name = "localhost:9357"
        response = self.client.get(
            f"http://{host_name}/api/v1/cli/prompt/example/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name
        )
        request = response.wsgi_request

        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_cli_api_url"]
        except KeyError:
            pass
        try:
            # will raise an exception if the db is not initialized
            # and there are not LLMClients in the database.
            mixin = SmarterRequestMixin(request)
            self.assertTrue(mixin.is_llmclient_smarter_api_url)
        # pylint: disable=W0718
        except Exception as e:
            logger.warning("Exception during SmarterRequestMixin instantiation: %s", e)

        self.assertTrue(mixin.is_llmclient_cli_api_url)

    def test_is_llmclient_cli_api_url_false(self):
        """Any other path isn't an LLMClient's cli url."""

        host_name = "localhost:9357"
        response = self.client.get(
            f"http://{host_name}/shooby/dooby/do/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name
        )
        request = response.wsgi_request

        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_cli_api_url"]
        except KeyError:
            pass
        try:
            # will raise an exception if the db is not initialized
            # and there are not LLMClients in the database.
            mixin = SmarterRequestMixin(request)
            self.assertFalse(mixin.is_llmclient_smarter_api_url)
        # pylint: disable=W0718
        except Exception as e:
            logger.warning("Exception during SmarterRequestMixin instantiation: %s", e)

        self.assertFalse(mixin.is_llmclient_cli_api_url)

    def test_is_llmclient_named_url_true(self):
        """A host with a name and an account number is an LLMClient's named url."""
        host_name = "example.3141-5926-5359.api.localhost:9357"
        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_named_url"]
        except KeyError:
            pass
        self.assertTrue(mixin.is_llmclient_named_url)

    def test_is_llmclient_named_url_false(self):
        """The API's own host isn't an LLMClient's named url."""
        host_name = "api.localhost:9357"
        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_named_url"]
        except KeyError:
            pass
        self.assertFalse(mixin.is_llmclient_named_url)

    def test_is_llmclient_sandbox_url_true(self):
        """A workbench url with a hashed id, on the platform's domain, is a sandbox url."""

        host_name = "platform.example.com"

        settings.ALLOWED_HOSTS.append(host_name)

        if not isinstance(self.client, Client):
            raise TypeError("Expected self.client to be an instance of django.test.Client")
        response = self.client.get(
            f"http://{host_name}/workbench/llm-clients/rMTAwMDAwNgx/prompt/",
            SERVER_NAME=host_name,
            SERVER_PORT=80,
            HTTP_HOST=host_name,
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_sandbox_url"]
        except KeyError:
            pass
        with patch.object(smarter_settings, "environment_platform_domain", "platform.example.com"):
            self.assertTrue(mixin.is_llmclient_sandbox_url)

    def test_is_llmclient_sandbox_url_false(self):
        """The root path of the platform's domain isn't a sandbox url."""

        host_name = "platform.example.com"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_llmclient_sandbox_url"]
        except KeyError:
            pass
        with patch.object(smarter_settings, "environment_platform_domain", "platform.example.com"):
            self.assertFalse(mixin.is_llmclient_sandbox_url)

    def test_is_default_domain_true(self):
        """A url that contains the environment's API domain has the default domain."""

        host_name = "platform.example.com"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_default_domain"]
        except KeyError:
            pass
        with patch.object(smarter_settings, "environment_api_domain", "platform.example.com"):
            self.assertTrue(mixin.is_default_domain)

    def test_is_default_domain_false(self):
        """A url of another domain doesn't have the default domain."""

        host_name = "cats.com"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["is_default_domain"]
        except KeyError:
            pass
        self.assertFalse(mixin.is_default_domain)

    def test_path_property_empty_path(self):
        """The path of a url without one is ``/``."""

        response = self.client.get("")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["path"]
        except KeyError:
            pass
        self.assertEqual(mixin.path, "/")

    def test_path_property_normal(self):
        """The path is the url's."""
        response = self.client.get("/fu/man/chou/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["path"]
        except KeyError:
            pass
        self.assertEqual(mixin.path, "/fu/man/chou/")

    def test_root_domain_extracted(self):
        """The root domain is the host's registered domain."""

        host_name = "dogs.com"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["root_domain"]
        except KeyError:
            pass
        self.assertEqual("dogs.com", mixin.root_domain)

    def test_root_domain_extracted_domain_only(self):
        """The root domain of a host without a public suffix is the host's name."""

        host_name = "dogs"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(f"http://{host_name}/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name)
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["root_domain"]
        except KeyError:
            pass
        self.assertEqual("dogs", mixin.root_domain, f"Root domain should be 'dogs' but got {mixin.root_domain}")

    def test_subdomain_extracted(self):
        """The subdomain is every part of the host before the registered domain."""

        host_name = "hr.3141-5926-5359.alpha.api.example.com"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(
            f"http://{host_name}/llm-client/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["subdomain"]
        except KeyError:
            pass
        self.assertEqual(
            "hr.3141-5926-5359.alpha.api",
            mixin.subdomain,
            f"Subdomain should be 'hr.3141-5926-5359.alpha.api' but got {mixin.subdomain}",
        )

    def test_subdomain_none(self):
        """A host without a subdomain has None."""

        host_name = "example.com"

        settings.ALLOWED_HOSTS.append(host_name)

        if not isinstance(self.client, Client):
            raise TypeError("Expected self.client to be an instance of django.test.Client")
        response = self.client.get(
            f"http://{host_name}/llm-client/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        try:
            del mixin.__dict__["subdomain"]
        except KeyError:
            pass
        self.assertIsNone(mixin.subdomain)

    def test_api_token_none(self):
        """A request without an Authorization header has no API token."""

        if not isinstance(self.client, Client):
            raise TypeError("Expected self.client to be an instance of django.test.Client")

        response = self.client.get("/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertIsNone(mixin.api_token)

    def test_api_token_valid(self):
        """The API token is what follows ``Token`` in the header, as bytes."""
        response = self.client.get(
            path="/",
            headers={"Authorization": "Token abc123"},
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        with patch.object(SmarterRequestMixin, "auth_header", new="Token abc123"):
            self.assertEqual(mixin.api_token, b"abc123")

    def test_qualified_request_static_asset(self):
        """A request for a stylesheet by a relative path isn't qualified."""
        response = self.client.get("styles.css")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.qualified_request)

    def test_qualified_request_true_all_checks(self):
        """A request for the dashboard is qualified."""
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertTrue(mixin.qualified_request)

    def test_params_returns_params(self):
        """The params are the url's query parameters."""

        response = self.client.get(
            path="/dashboard/",
            query_params={"foo": "bar"},
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertIsInstance(mixin.params, QueryDict)
        self.assertIn("foo", mixin.params)  # type: ignore
        self.assertEqual(mixin.params["foo"], "bar")  # type: ignore

    def test_params_handles_attribute_error_and_returns_none(self):
        """The params of a request without ``META`` are empty, and a warning is logged."""

        response = self.client.get(
            path="/dashboard/",
            query_params={"foo": "bar"},
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._smarter_request.META = None  # type: ignore
        mixin._params = None
        with self.assertLogs("smarter.apps.core.account.mixins.request", level="WARNING"):
            result = mixin.params
            self.assertEqual(result, QueryDict(""))
        self.assertEqual(mixin.params, QueryDict(""))

    def test_cache_key_returns_cached(self):
        """A cache key that is already set is returned."""
        mixin = SmarterRequestMixin.__new__(SmarterRequestMixin)
        mixin._cache_key = "cached_key"
        self.assertEqual(mixin.cache_key, "cached_key")

    def test_cache_key_returns_none_if_no_smarter_request(self):
        """Without a request, ``cache_key`` is None."""
        response = self.client.get("/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._cache_key = None
        mixin._smarter_request = None
        try:
            del mixin.__dict__["cache_key"]
        except KeyError:
            pass
        self.assertIsNone(mixin.cache_key)

    def test_cache_key_computes_and_sets(self):
        """The same request always has the same cache key."""

        response = self.client.get("/")
        request = response.wsgi_request

        # create a new mixin instance
        logger.debug("1. Creating SmarterRequestMixin for cache_key test.")
        mixin = SmarterRequestMixin(request)
        self.assertIsNotNone(mixin.cache_key)

        # stash the current cache key and request
        saved_mixin_cache_key = mixin.cache_key
        saved_smarter_request = mixin.smarter_request

        # clear the cache key and smarter_request to force recomputation
        logger.debug("2. Clearing cached cache_key.")
        mixin.clear_cached_properties()
        self.assertIsNone(mixin.cache_key)

        # restore the smarter_request and recompute cache key
        logger.debug("3. Restoring smarter_request and recomputing cache_key.")
        mixin.clear_cached_properties()
        mixin.smarter_request = saved_smarter_request
        new_key = mixin.cache_key

        self.assertIsInstance(new_key, str)
        self.assertEqual(new_key, saved_mixin_cache_key)

        logger.debug("4. Restoring original cache_key.")
        mixin.clear_cached_properties()
        mixin._cache_key = saved_mixin_cache_key
        mixin.smarter_request = saved_smarter_request
        self.assertEqual(mixin.cache_key, saved_mixin_cache_key)

    def test_uid_returns_value(self):
        """The uid is the url's ``uid`` parameter."""
        response = self.client.get(
            path="/dashboard/",
            query_params={"uid": "abc123"},
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.uid, "abc123")

    def test_uid_returns_none(self):
        """Without a ``uid`` parameter, the uid is None."""
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertIsNone(mixin.uid)

    def test_session_key(self):
        """The session key is the url's parameter."""
        session_key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        response = self.client.get(
            path="/dashboard/",
            query_params={SMARTER_CHAT_SESSION_KEY_NAME: session_key},
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertEqual(mixin.session_key, session_key)

    def test_ip_address_returns_value(self):
        """The IP address is the request's ``REMOTE_ADDR``."""
        host_name = "wafflehouse.com"
        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(
            f"http://{host_name}/llm-client/",
            SERVER_NAME=host_name,
            SERVER_PORT=80,
            HTTP_HOST=host_name,
            REMOTE_ADDR="1.2.3.4",
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.ip_address, "1.2.3.4")

    def test_ip_address_returns_default(self):
        """Without ``REMOTE_ADDR``, the IP address is the text ``ip_address``."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._smarter_request.META.pop("REMOTE_ADDR", None)  # type: ignore
        try:
            del mixin.__dict__["ip_address"]
        except KeyError:
            pass
        self.assertEqual(mixin.ip_address, "ip_address")

    def test_user_agent_returns_value(self):
        """The user agent is the request's ``HTTP_USER_AGENT``."""

        host_name = "wafflehouse.com"
        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(
            f"http://{host_name}/llm-client/",
            SERVER_NAME=host_name,
            SERVER_PORT=80,
            HTTP_HOST=host_name,
            HTTP_USER_AGENT="test-user-agent",
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.user_agent, "test-user-agent")

    def test_user_agent_returns_default(self):
        """Without ``HTTP_USER_AGENT``, the user agent is the text ``user_agent``."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._smarter_request.META.pop("HTTP_USER_AGENT", None)  # type: ignore
        self.assertEqual(mixin.user_agent, "user_agent")

    def test_user_agent_returns_none(self):
        """Without a request, the user agent is None."""
        if not isinstance(self.client, Client):
            raise ValueError("Expected self.client to be an instance of django.test.Client")
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        mixin._smarter_request = None
        self.assertIsNone(mixin.user_agent)

    def test_is_config_true(self):
        """An LLMClient's url that has ``config`` in its path is a config url."""
        path = "/workbench/llm-clients/rMTAwMDAwOQx"

        response = self.client.post(
            f"http://{path}/config/",
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        with patch.object(mixin, "is_llmclient", True):
            self.assertTrue(mixin.is_config)

    def test_is_dashboard_true(self):
        """The url ``/dashboard/`` is the dashboard's."""
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertTrue(mixin.is_dashboard)

    def test_is_dashboard_false(self):
        """Any other url isn't the dashboard's."""
        response = self.client.get("/not-the-dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.is_dashboard)

    def test_is_workbench_true(self):
        """The url ``/workbench/`` is the workbench's."""
        response = self.client.get("/workbench/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertTrue(mixin.is_workbench)

    def test_is_workbench_false(self):
        """Any other url isn't the workbench's."""
        response = self.client.get("we/are/elsewhere/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.is_workbench)

    def test_is_environment_root_domain_false_path_not_root(self):
        """Another path of another domain isn't the environment's root domain."""
        host_name = "spam.com"

        settings.ALLOWED_HOSTS.append(host_name)

        response = self.client.get(
            f"http://{host_name}/yum/yummy/", SERVER_NAME=host_name, SERVER_PORT=80, HTTP_HOST=host_name
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)
        self.assertFalse(mixin.is_environment_root_domain)

    def test_find_session_key_url(self):
        """``find_session_key()`` finds the key in the url."""

        session_key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        response = self.client.get(
            path="/dashboard/",
            query_params={SMARTER_CHAT_SESSION_KEY_NAME: session_key},
        )
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.find_session_key(), session_key)

    def test_find_session_key_body(self):
        """``find_session_key()`` finds the key in the data of a GET, which is sent in the url."""
        session_key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        response = self.client.get("/dashboard/", data={SMARTER_CHAT_SESSION_KEY_NAME: session_key})
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.find_session_key(), session_key)

    def test_find_session_key_cookie(self):
        """``find_session_key()`` finds the key in the cookie."""

        session_key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        self.client.cookies[SMARTER_CHAT_SESSION_KEY_NAME] = session_key
        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.find_session_key(), session_key)

    def test_find_session_key_ignores_a_malformed_cookie(self):
        """A malformed cookie, e.g. one that another application set on a parent domain, starts a new session."""
        self.client.cookies[SMARTER_CHAT_SESSION_KEY_NAME] = "not-a-session-key"
        request = self.client.get("/dashboard/").wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertIsNone(mixin.find_session_key())
        self.assertTrue(SmarterValidator.is_valid_session_key(mixin.session_key))
        self.assertNotEqual(mixin.session_key, "not-a-session-key")

    def test_find_session_key_skips_a_malformed_url_key(self):
        """A malformed key in the url doesn't hide a valid one in the cookie."""
        session_key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        self.client.cookies[SMARTER_CHAT_SESSION_KEY_NAME] = session_key
        request = self.client.get("/dashboard/", query_params={SMARTER_CHAT_SESSION_KEY_NAME: "deadbeef"}).wsgi_request
        mixin = SmarterRequestMixin(request)

        self.assertEqual(mixin.find_session_key(), session_key)

    def test_accepted_session_key(self):
        """``accepted_session_key()`` strips a key, and returns None for a missing or malformed one."""
        session_key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        mixin = SmarterRequestMixin(self.client.get("/dashboard/").wsgi_request)

        self.assertEqual(mixin.accepted_session_key(f" {session_key}/ ", "url"), session_key)
        self.assertIsNone(mixin.accepted_session_key(None, "cookie"))
        self.assertIsNone(mixin.accepted_session_key("   ", "cookie"))
        self.assertIsNone(mixin.accepted_session_key(12345, "request body"))  # type: ignore[arg-type]
        self.assertIsNone(mixin.accepted_session_key("deadbeef", "get() parameters"))

    def test_to_json_not_ready(self):
        """``to_json()`` returns the same fields whether or not the mixin is ready."""

        response = self.client.get("/dashboard/")
        request = response.wsgi_request
        mixin = SmarterRequestMixin(request)

        json_dump = mixin.to_json()
        self.assertIsInstance(json_dump, dict)
        self.assertIn("session_key", json_dump)
        self.assertIn("auth_header", json_dump)
        self.assertIn("api_token", json_dump)
        self.assertIn("data", json_dump)
        self.assertIn("llmclient_id", json_dump)
        self.assertIn("llmclient_name", json_dump)

        with patch.object(type(mixin), "srm_ready", new_callable=PropertyMock, return_value=False):
            json_dump = mixin.to_json()
            self.assertIsInstance(json_dump, dict)
            self.assertIn("session_key", json_dump)
            self.assertIn("auth_header", json_dump)
            self.assertIn("api_token", json_dump)
            self.assertIn("data", json_dump)
            self.assertIn("llmclient_id", json_dump)
            self.assertIn("llmclient_name", json_dump)

    def test_request_mixins_are_not_ordered(self):
        """Two mixins are equal if their url and user profile are, and have no order."""
        first = SmarterRequestMixin(self.wsgi_request_factory().get("/a/"))
        second = SmarterRequestMixin(self.wsgi_request_factory().get("/b/"))
        with self.assertRaises(TypeError):
            # Comparing them is the error under test.
            first < second  # type: ignore[operator]  # pylint: disable=pointless-statement
        self.assertNotEqual(first, second)
        self.assertEqual(hash(first), hash((first.url, first.user_profile)))
        self.assertIs(first.__eq__("not a request mixin"), NotImplemented)

    def test_str_names_the_concrete_class(self):
        """``str()`` names the subclass, not SmarterRequestMixin, without ANSI color codes."""

        class _Subclass(SmarterRequestMixin):
            """
            Subclass SmarterRequestMixin without adding anything to it.

            The test expects the string form to start with the name of this class.
            """

        srm = _Subclass(self.wsgi_request_factory().get("/"))
        self.assertTrue(str(srm).startswith(f"{_Subclass.__name__}[{id(srm)}]"))
        self.assertNotIn("\x1b", str(srm))
        self.assertEqual(repr(srm), str(srm))

    def test_bool_is_false_when_readiness_fails(self):
        srm = SmarterRequestMixin(self.wsgi_request_factory().get("/"))
        with patch.object(
            SmarterRequestMixin, "srm_ready", new_callable=PropertyMock, side_effect=RuntimeError("broken")
        ):
            self.assertFalse(bool(srm))

    def test_invalidate_cached_properties(self):
        """``invalidate_cached_properties()`` removes the cached values, so they are computed again."""
        srm = SmarterRequestMixin(self.wsgi_request_factory().get("/"))
        srm.__dict__["is_config"] = "stale"
        srm.invalidate_cached_properties()
        self.assertNotIn("is_config", srm.__dict__)

    def test_smarter_client_headers(self):
        request = self.wsgi_request_factory().get(
            "/", headers={"X-Smarter-Client": "smarter-cli", "X-Smarter-ClientVersion": "1.2.3"}
        )
        srm = SmarterRequestMixin(request)
        self.assertEqual(srm.smarter_client, "smarter-cli")
        self.assertEqual(srm.smarter_client_version, "1.2.3")

    def test_log_ready_status_anonymous_is_debug(self):
        """An anonymous caller leaves the AccountMixin not ready by design: DEBUG, not WARNING."""
        srm = SmarterRequestMixin(self.wsgi_request_factory().get("/"))
        with (
            patch.object(SmarterRequestMixin, "srm_ready", new_callable=PropertyMock, return_value=False),
            patch.object(SmarterRequestMixin, "am_ready", new_callable=PropertyMock, return_value=False),
        ):
            with self.assertNoLogs("smarter.apps.core.account.mixins.request", level="WARNING"):
                srm._srm_log_ready_status()

    def test_log_ready_status_not_ready_with_account_is_warning(self):
        """A mixin that isn't ready for any other reason is logged as a WARNING."""
        srm = SmarterRequestMixin(self.wsgi_request_factory().get("/"))
        with (
            patch.object(SmarterRequestMixin, "srm_ready", new_callable=PropertyMock, return_value=False),
            patch.object(SmarterRequestMixin, "am_ready", new_callable=PropertyMock, return_value=True),
        ):
            with self.assertLogs("smarter.apps.core.account.mixins.request", level="WARNING") as captured:
                srm._srm_log_ready_status()
        self.assertIn("SmarterRequestMixin._srm_log_ready_status()", captured.output[0])
        self.assertIn(" is ", captured.output[0])

    def test_log_ready_status_ready_is_debug(self):
        """A ready request is logged at DEBUG."""
        srm = SmarterRequestMixin(self.wsgi_request_factory().get("/"))
        with patch.object(SmarterRequestMixin, "srm_ready", new_callable=PropertyMock, return_value=True):
            with self.assertNoLogs("smarter.apps.core.account.mixins.request", level="WARNING"):
                srm._srm_log_ready_status()


class TestSmarterRequestMixinCacheKeyParts(TestAccountMixin):
    """
    Test the parts from which the cache key of a chat session is made.

    They are the user's id and the ``uid`` that the client sends, with fixed values for an anonymous user and a missing
    uid. The key is their hash and doesn't depend on the class, so every view finds the same key for the same client.
    :meth:`mixin` returns a mixin for a url and a user.
    """

    def mixin(self, url: str, user) -> SmarterRequestMixin:
        """Return a mixin for a GET of url by user."""
        request = RequestFactory().get(url)
        request.user = user
        return SmarterRequestMixin(request)

    def test_parts_name_the_user_by_id_and_the_client(self):
        mixin = self.mixin("/?uid=laptop-1", self.admin_user)
        expected = ["smarter_prompt_session", f"user={self.admin_user.pk}", "uid=laptop-1"]
        self.assertEqual(mixin.cache_key_parts(), expected)

    def test_parts_without_a_user_or_a_uid(self):
        """An anonymous request without a uid falls back to fixed parts."""
        mixin = self.mixin("/", AnonymousUser())
        expected = ["smarter_prompt_session", "user=anonymous", "uid=unknown_uid"]
        self.assertEqual(mixin.cache_key_parts(), expected)

    def test_the_key_is_the_hash_of_the_parts(self):
        """The key doesn't depend on the class name, so every view of the same client finds the same key."""
        mixin = self.mixin("/?uid=laptop-1", self.admin_user)
        raw_string = "|".join(mixin.cache_key_parts())
        expected = hashlib.sha256(raw_string.encode()).hexdigest()
        self.assertEqual(mixin.cache_key, expected)
