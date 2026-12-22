"""
Test smarter.apps.backoffice.mcpclient.oauth and its views: an oauth2 MCPClient's OAuth authorization (issue #1289).

Every HTTP request goes to :class:`FakeAuthorizationServer`, an in-memory MCP server and authorization server that
:func:`fake_servers` installs in place of :func:`smarter.apps.backoffice.mcpclient.oauth.http_client`. Nothing leaves the test.
"""

import base64
import hashlib
import json
import time
from contextlib import contextmanager
from datetime import timedelta
from typing import Optional
from unittest import mock
from urllib.parse import parse_qs, urlparse

import httpx2
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.backoffice.connection.tests.factories import secret_factory
from smarter.apps.backoffice.mcpclient.connection import MCPServerConnection
from smarter.apps.backoffice.mcpclient.contract.models import MCPClientApiOAuth
from smarter.apps.backoffice.mcpclient.exceptions import SmarterMCPClientOAuthError
from smarter.apps.backoffice.mcpclient.models import (
    MCPAuthType,
    MCPClient,
    MCPConnectionStatus,
)
from smarter.apps.backoffice.mcpclient.oauth import (
    PENDING_AUTHORIZATIONS_SESSION_KEY,
    REFRESH_TOKEN_SECRET_SUFFIX,
    PendingAuthorization,
    complete_authorization,
    current_access_token,
    refresh_lock_key,
    start_authorization,
)
from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames as Names
from smarter.apps.backoffice.mcpclient.views.oauth import callback_url
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType

from .base_classes import MCPClientTestBase

ENDPOINT_URL = "https://mcp.example.com/mcp"
RESOURCE_METADATA_URL = "https://mcp.example.com/.well-known/oauth-protected-resource/mcp"
ISSUER = "https://auth.example.com/"
REDIRECT_URI = "https://platform.example.com/mcpclient/oauth/callback/"
ACCESS_TOKEN = "first-access-token"
REFRESH_TOKEN = "first-refresh-token"


class FakeAuthorizationServer:
    """
    An MCP server that requires OAuth, and its authorization server, answering httpx2 requests in memory.

    Each attribute changes one behavior, e.g. :attr:`publishes_metadata` False for a server without metadata.
    :attr:`requests` records every request, for the assertions.
    """

    def __init__(self) -> None:
        self.publishes_metadata = True
        self.supports_registration = True
        self.refuse_refresh = False
        self.token_number = 0
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        """Answer one request."""
        self.requests.append(request)
        url = str(request.url)
        if url == ENDPOINT_URL:
            header = f'Bearer resource_metadata="{RESOURCE_METADATA_URL}", scope="read write"'
            return httpx2.Response(401, headers={"WWW-Authenticate": header})
        if not self.publishes_metadata:
            return httpx2.Response(404)
        if url == RESOURCE_METADATA_URL:
            return httpx2.Response(200, json={"resource": ENDPOINT_URL, "authorization_servers": [ISSUER]})
        if url == "https://auth.example.com/.well-known/oauth-authorization-server":
            return httpx2.Response(200, json=self.metadata())
        if url == "https://auth.example.com/register":
            return self.register(request)
        if url == "https://auth.example.com/token":
            return self.token(request)
        return httpx2.Response(404)

    def metadata(self) -> SmarterDictType:
        """The authorization server's metadata (RFC 8414)."""
        metadata: SmarterDictType = {
            "issuer": ISSUER,
            "authorization_endpoint": "https://auth.example.com/authorize",
            "token_endpoint": "https://auth.example.com/token",
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
        }
        if self.supports_registration:
            metadata["registration_endpoint"] = "https://auth.example.com/register"
        return metadata

    def register(self, request: httpx2.Request) -> httpx2.Response:
        """Register a client (RFC 7591)."""
        body = json.loads(request.content)
        information = {**body, "client_id": "registered-client"}
        return httpx2.Response(201, json=information)

    def token(self, request: httpx2.Request) -> httpx2.Response:
        """Issue tokens, or refuse a refresh with invalid_grant."""
        form = self.form(request)
        if form["grant_type"] == "refresh_token" and self.refuse_refresh:
            return httpx2.Response(400, json={"error": "invalid_grant", "error_description": "secret detail"})
        self.token_number += 1
        tokens = {
            "access_token": f"access-token-{self.token_number}",
            "token_type": "Bearer",
            "expires_in": 3600,
            "refresh_token": f"refresh-token-{self.token_number}",
        }
        return httpx2.Response(200, json=tokens)

    @staticmethod
    def form(request: httpx2.Request) -> dict[str, str]:
        """The form data of a token request."""
        parsed = parse_qs(request.content.decode())
        form = {key: values[0] for key, values in parsed.items()}
        return form

    def token_requests(self) -> list[httpx2.Request]:
        """The requests to the token endpoint."""
        requests = [r for r in self.requests if str(r.url) == "https://auth.example.com/token"]
        return requests


@contextmanager
def fake_servers(server: Optional[FakeAuthorizationServer] = None):
    """
    Send every request of the OAuth flow to a :class:`FakeAuthorizationServer`.

    :param server: The fake servers. A new one by default.
    :yields: The fake servers.
    """
    server = server or FakeAuthorizationServer()

    def client() -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(server.handle))

    with mock.patch("smarter.apps.backoffice.mcpclient.oauth.http_client", client):
        yield server


class OAuthTestBase(MCPClientTestBase):
    """An oauth2 MCPClient per test, with a credentials Secret of its owner's."""

    def setUp(self):
        super().setUp()
        name = f"oauth_{self.hash_suffix}_{self._testMethodName}"[:60]
        self.credentials = secret_factory(self.user_profile, f"{name}_token", "pasted-static-token")
        self.addCleanup(Secret.objects.filter(user_profile=self.user_profile, name__startswith=name).delete)
        self.oauth_mcpclient = self.new_mcpclient(
            name,
            auth_type=MCPAuthType.OAUTH2,
            credentials=self.credentials,
            endpoint_url=ENDPOINT_URL,
        )

    def authorize(self, server: FakeAuthorizationServer) -> PendingAuthorization:
        """Run the whole flow against the fake servers, and return the authorization that it completed."""
        _, pending = start_authorization(self.oauth_mcpclient, REDIRECT_URI)
        self.oauth_mcpclient.refresh_from_db()
        complete_authorization(self.oauth_mcpclient, pending, "the-code", ISSUER)
        self.oauth_mcpclient.refresh_from_db()
        return pending


class TestAuthorization(OAuthTestBase):
    """Discovery, registration, PKCE and the token exchange."""

    def test_the_authorization_url(self):
        """The url carries PKCE's S256 challenge, a state, the resource (RFC 8707) and the scopes the server asked for."""
        with fake_servers():
            authorization_url, pending = start_authorization(self.oauth_mcpclient, REDIRECT_URI)
        parsed = urlparse(authorization_url)
        self.assertEqual(f"{parsed.scheme}://{parsed.netloc}{parsed.path}", "https://auth.example.com/authorize")
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        self.assertEqual(query["response_type"], "code")
        self.assertEqual(query["client_id"], "registered-client")
        self.assertEqual(query["redirect_uri"], REDIRECT_URI)
        self.assertEqual(query["state"], pending.state)
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertEqual(query["resource"], ENDPOINT_URL)
        self.assertEqual(query["scope"], "read write")
        digest = hashlib.sha256(pending.code_verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        self.assertEqual(query["code_challenge"], challenge)
        self.assertEqual(pending.mcpclient_id, self.oauth_mcpclient.pk)

    def test_discovery_and_registration_are_saved(self):
        """The authorization server and Smarter's client there are saved in the oauth field, without a token."""
        with fake_servers() as server:
            start_authorization(self.oauth_mcpclient, REDIRECT_URI)
        self.oauth_mcpclient.refresh_from_db()
        saved = MCPClientApiOAuth.of(self.oauth_mcpclient).server
        assert saved is not None
        self.assertEqual(saved.issuer, ISSUER)
        self.assertEqual(saved.token_endpoint, "https://auth.example.com/token")
        self.assertEqual(saved.client_id, "registered-client")
        self.assertEqual(saved.token_endpoint_auth_method, "none")
        registration = [r for r in server.requests if str(r.url).endswith("/register")][0]
        body = json.loads(registration.content)
        self.assertEqual(body["redirect_uris"], [REDIRECT_URI])
        self.assertEqual(body["token_endpoint_auth_method"], "none")

    def test_the_code_is_exchanged_with_its_verifier(self):
        """The token request sends the code, the PKCE verifier and the resource, and the tokens are stored."""
        with fake_servers() as server:
            pending = self.authorize(server)
        exchange = FakeAuthorizationServer.form(server.token_requests()[0])
        self.assertEqual(exchange["grant_type"], "authorization_code")
        self.assertEqual(exchange["code"], "the-code")
        self.assertEqual(exchange["code_verifier"], pending.code_verifier)
        self.assertEqual(exchange["resource"], ENDPOINT_URL)
        self.assertEqual(exchange["redirect_uri"], REDIRECT_URI)
        credentials = Secret.objects.get(pk=self.credentials.pk)
        self.assertEqual(credentials.get_secret(), "access-token-1")
        self.assertIsNotNone(credentials.expires_at)
        refresh_secret = self.oauth_mcpclient.oauth_refresh_token
        assert refresh_secret is not None
        self.assertEqual(refresh_secret.name, f"{self.credentials.name}{REFRESH_TOKEN_SECRET_SUFFIX}")
        self.assertEqual(refresh_secret.user_profile_id, self.user_profile.pk)
        self.assertEqual(refresh_secret.get_secret(), "refresh-token-1")

    def test_the_connection_sends_the_access_token(self):
        """The MCP connection sends the stored access token, as a bearer token."""
        with fake_servers() as server:
            self.authorize(server)
        headers = MCPServerConnection(self.oauth_mcpclient).request_headers()
        self.assertEqual(headers["Authorization"], "Bearer access-token-1")

    def test_a_never_authorized_mcpclient_sends_its_secret(self):
        """An oauth2 MCPClient that Smarter never authorized sends its credentials Secret as it is: a static token."""
        self.assertIsNone(current_access_token(self.oauth_mcpclient))
        headers = MCPServerConnection(self.oauth_mcpclient).request_headers()
        self.assertEqual(headers["Authorization"], "Bearer pasted-static-token")

    def test_another_issuer_is_refused(self):
        """A callback whose iss isn't the authorization server's is refused (RFC 9207)."""
        with fake_servers():
            _, pending = start_authorization(self.oauth_mcpclient, REDIRECT_URI)
            self.oauth_mcpclient.refresh_from_db()
            with self.assertRaises(SmarterMCPClientOAuthError):
                complete_authorization(self.oauth_mcpclient, pending, "the-code", "https://evil.example.com/")

    def test_an_expired_authorization_is_refused(self):
        """An authorization that waited too long at the authorization server is refused."""
        with fake_servers():
            _, pending = start_authorization(self.oauth_mcpclient, REDIRECT_URI)
            self.oauth_mcpclient.refresh_from_db()
            pending.expires_at = time.time() - 1
            with self.assertRaises(SmarterMCPClientOAuthError):
                complete_authorization(self.oauth_mcpclient, pending, "the-code", ISSUER)

    def test_a_server_without_metadata(self):
        """A server that publishes no OAuth metadata can't be authorized, and the error says what to do instead."""
        server = FakeAuthorizationServer()
        server.publishes_metadata = False
        with fake_servers(server):
            with self.assertRaises(SmarterMCPClientOAuthError) as raised:
                start_authorization(self.oauth_mcpclient, REDIRECT_URI)
        self.assertIn("publishes no OAuth metadata", str(raised.exception))

    def test_a_server_without_registration_needs_a_client_id(self):
        """Without Dynamic Client Registration, the manifest must name a client id."""
        server = FakeAuthorizationServer()
        server.supports_registration = False
        with fake_servers(server):
            with self.assertRaises(SmarterMCPClientOAuthError) as raised:
                start_authorization(self.oauth_mcpclient, REDIRECT_URI)
        self.assertIn("clientId", str(raised.exception))

    def test_a_configured_client_with_a_secret(self):
        """A client id and secret from the manifest authenticate at the token endpoint with HTTP Basic."""
        client_secret = secret_factory(self.user_profile, f"{self.credentials.name}_cs", "the client secret")
        oauth = {"config": {"clientId": "my client", "clientSecret": client_secret.name}}
        MCPClient.objects.filter(pk=self.oauth_mcpclient.pk).update(oauth=oauth)
        self.oauth_mcpclient.refresh_from_db()
        server = FakeAuthorizationServer()
        server.supports_registration = False
        with fake_servers(server):
            self.authorize(server)
        exchange = server.token_requests()[0]
        expected = base64.b64encode(b"my%20client:the%20client%20secret").decode()
        self.assertEqual(exchange.headers["Authorization"], f"Basic {expected}")
        self.assertNotIn("client_secret", FakeAuthorizationServer.form(exchange))

    def test_a_shared_credentials_secret_is_refused(self):
        """Smarter writes the access token into the credentials Secret, so it must be the owner's own."""
        others = secret_factory(self.non_admin_user_profile, f"{self.credentials.name}_other", "x")
        self.addCleanup(others.delete)
        MCPClient.objects.filter(pk=self.oauth_mcpclient.pk).update(credentials=others)
        self.oauth_mcpclient.refresh_from_db()
        with fake_servers():
            with self.assertRaises(SmarterMCPClientOAuthError) as raised:
                start_authorization(self.oauth_mcpclient, REDIRECT_URI)
        self.assertIn("belongs to another user", str(raised.exception))

    def test_only_oauth2(self):
        """An MCPClient of another authType can't be authorized."""
        mcpclient = self.new_mcpclient(f"bearer_{self.hash_suffix}", auth_type=MCPAuthType.BEARER_TOKEN)
        with self.assertRaises(SmarterMCPClientOAuthError):
            start_authorization(mcpclient, REDIRECT_URI)


class TestRefresh(OAuthTestBase):
    """The access token is refreshed before it expires, in the app."""

    def expire(self) -> None:
        """Make the stored access token about to expire."""
        soon = timezone.now() + timedelta(seconds=5)
        Secret.objects.filter(pk=self.credentials.pk).update(expires_at=soon)
        self.oauth_mcpclient.refresh_from_db()

    def test_an_expiring_token_is_refreshed(self):
        """A token that expires within the margin is refreshed, with the resource, and the new tokens replace the old."""
        with fake_servers() as server:
            self.authorize(server)
            self.expire()
            token = current_access_token(self.oauth_mcpclient)
        self.assertEqual(token, "access-token-2")
        refresh = FakeAuthorizationServer.form(server.token_requests()[1])
        self.assertEqual(refresh["grant_type"], "refresh_token")
        self.assertEqual(refresh["refresh_token"], "refresh-token-1")
        self.assertEqual(refresh["resource"], ENDPOINT_URL)
        self.oauth_mcpclient.refresh_from_db()
        refresh_secret = self.oauth_mcpclient.oauth_refresh_token
        assert refresh_secret is not None
        self.assertEqual(refresh_secret.get_secret(), "refresh-token-2")

    def test_a_fresh_token_is_not_refreshed(self):
        """A token that isn't about to expire is used as it is."""
        with fake_servers() as server:
            self.authorize(server)
            token = current_access_token(self.oauth_mcpclient)
        self.assertEqual(token, "access-token-1")
        self.assertEqual(len(server.token_requests()), 1)

    def test_an_expired_refresh_token(self):
        """A refused refresh token puts the MCPClient in error, says to authorize it again, and quotes nothing."""
        with fake_servers() as server:
            self.authorize(server)
            self.expire()
            server.refuse_refresh = True
            with self.assertRaises(SmarterMCPClientOAuthError) as raised:
                current_access_token(self.oauth_mcpclient)
        message = str(raised.exception)
        self.assertIn("authorized again", message)
        self.assertIn("invalid_grant", message)
        self.assertNotIn("secret detail", message)
        self.oauth_mcpclient.refresh_from_db()
        self.assertEqual(self.oauth_mcpclient.status, MCPConnectionStatus.ERROR)
        self.assertIn("authorized again", self.oauth_mcpclient.last_error or "")

    def test_another_process_is_refreshing(self):
        """While another process holds the lock, this one waits for its token, and spends no refresh token."""
        with fake_servers() as server:
            self.authorize(server)
            self.expire()
            later = timezone.now() + timedelta(hours=1)
            Secret.objects.filter(pk=self.credentials.pk).update(expires_at=later)
            with mock.patch("smarter.apps.backoffice.mcpclient.oauth.lazy_cache") as cache:
                cache.add.return_value = False
                with mock.patch("smarter.apps.backoffice.mcpclient.oauth.time.sleep"):
                    token = current_access_token(self.oauth_mcpclient)
        self.assertEqual(token, "access-token-1")
        self.assertEqual(len(server.token_requests()), 1)
        self.assertTrue(refresh_lock_key(self.oauth_mcpclient).endswith(str(self.oauth_mcpclient.pk)))


class TestForgetting(OAuthTestBase):
    """An authorization is bound to its server, and its refresh token's Secret to its MCPClient."""

    def test_a_new_endpoint_forgets_the_authorization(self):
        """Another endpoint url forgets the authorization server and deletes the refresh token's Secret."""
        with fake_servers() as server:
            self.authorize(server)
        refresh_secret_id = self.oauth_mcpclient.oauth_refresh_token_id
        assert refresh_secret_id is not None
        self.oauth_mcpclient.endpoint_url = "https://other.example.com/mcp"
        self.oauth_mcpclient.save()
        self.oauth_mcpclient.refresh_from_db()
        self.assertIsNone(MCPClientApiOAuth.of(self.oauth_mcpclient).server)
        self.assertIsNone(self.oauth_mcpclient.oauth_refresh_token_id)
        self.assertFalse(Secret.objects.filter(pk=refresh_secret_id).exists())

    def test_deleting_the_mcpclient_deletes_its_refresh_token(self):
        """The refresh token's Secret goes with its MCPClient; the credentials Secret stays."""
        with fake_servers() as server:
            self.authorize(server)
        refresh_secret_id = self.oauth_mcpclient.oauth_refresh_token_id
        assert refresh_secret_id is not None
        self.oauth_mcpclient.delete()
        self.assertFalse(Secret.objects.filter(pk=refresh_secret_id).exists())
        self.assertTrue(Secret.objects.filter(pk=self.credentials.pk).exists())


class TestOAuthViews(OAuthTestBase):
    """The console's Authorize action and the installation's callback."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)

    def authorize_url(self) -> str:
        """The Authorize action's url for the test's MCPClient."""
        return reverse(
            f"{Names.namespace}:{Names.oauth_authorize}", kwargs={"hashed_id": self.oauth_mcpclient.hashed_id}
        )

    def callback(self, **parameters: str):
        """Send the browser back to the callback, as the authorization server would."""
        path = reverse(f"{Names.namespace}:{Names.oauth_callback}")
        response = self.client.get(path, parameters)
        return response

    def test_the_whole_flow(self):
        """Authorize redirects to the authorization server; the callback stores the tokens and shows the MCPClient."""
        with fake_servers():
            response = self.client.get(self.authorize_url())
            self.assertEqual(response.status_code, 302)
            location = response["Location"]
            self.assertTrue(location.startswith("https://auth.example.com/authorize?"))
            query = {key: values[0] for key, values in parse_qs(urlparse(location).query).items()}
            self.assertEqual(query["redirect_uri"], callback_url())
            response = self.callback(code="the-code", state=query["state"], iss=ISSUER)
        self.assertEqual(response.status_code, 302)
        self.assertIn(self.oauth_mcpclient.hashed_id, response["Location"])
        self.assertTrue(response["Location"].endswith("?oauth=authorized"))
        self.assertEqual(Secret.objects.get(pk=self.credentials.pk).get_secret(), "access-token-1")
        self.assertEqual(self.client.session[PENDING_AUTHORIZATIONS_SESSION_KEY], {})

    def test_a_state_is_used_once(self):
        """A callback whose state the user didn't start, or already used, fails."""
        with fake_servers():
            response = self.client.get(self.authorize_url())
            state = parse_qs(urlparse(response["Location"]).query)["state"][0]
            self.callback(code="the-code", state=state, iss=ISSUER)
            again = self.callback(code="the-code", state=state, iss=ISSUER)
        self.assertTrue(again["Location"].endswith("?oauth=failed"))

    def test_a_refusal_is_recorded(self):
        """A user who denies at the authorization server sees failed, and the MCPClient's last error says why."""
        with fake_servers():
            response = self.client.get(self.authorize_url())
            state = parse_qs(urlparse(response["Location"]).query)["state"][0]
            response = self.callback(error="access_denied", state=state)
        self.assertTrue(response["Location"].endswith("?oauth=failed"))
        self.oauth_mcpclient.refresh_from_db()
        self.assertIn("access_denied", self.oauth_mcpclient.last_error or "")

    def test_a_failed_start_is_recorded(self):
        """A server that can't be authorized sends the user back to the MCPClient, whose last error says why."""
        server = FakeAuthorizationServer()
        server.publishes_metadata = False
        with fake_servers(server):
            response = self.client.get(self.authorize_url())
        self.assertTrue(response["Location"].endswith("?oauth=failed"))
        self.oauth_mcpclient.refresh_from_db()
        self.assertIn("publishes no OAuth metadata", self.oauth_mcpclient.last_error or "")

    def test_another_users_mcpclient(self):
        """A user who may not change the MCPClient can't authorize it."""
        self.client.force_login(self.non_admin_user)
        with fake_servers() as server:
            response = self.client.get(self.authorize_url())
        self.assertTrue(response["Location"].endswith("?oauth=failed"))
        self.assertEqual(server.requests, [])
