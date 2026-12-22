"""
OAuth 2.1 authorization of an oauth2 MCPClient, as the MCP authorization specification describes (issue #1289).

An MCPClient whose ``authType`` is ``oauth2`` sends an access token to its MCP server. Its owner can paste one into
its credentials Secret, as before, or have Smarter obtain it: the console's Authorize action runs the authorization
code flow with PKCE, and Smarter keeps the token fresh.

1. :func:`start_authorization` discovers the MCP server's authorization server: the server's protected resource
   metadata (RFC 9728), found from its ``WWW-Authenticate`` header or its well-known url, then the authorization
   server's metadata (RFC 8414). A server without either is refused. It registers Smarter as a public client
   (Dynamic Client Registration, RFC 7591) unless the manifest names a client id, and returns the authorization url,
   with the code challenge (PKCE, S256), a random ``state`` and the ``resource`` (RFC 8707).
2. The user approves at the authorization server, which redirects to the installation's callback url.
   :func:`complete_authorization` checks the ``state`` and the issuer (RFC 9207), exchanges the code for tokens, and
   stores them.
3. :func:`current_access_token` returns the access token before each connection, and refreshes it first when it
   expires within :data:`REFRESH_MARGIN`. A cache lock keeps two processes from spending one refresh token twice.

The tokens are Smarter Secrets of the MCPClient's owner, Fernet-encrypted like every Secret: the access token in the
MCPClient's credentials Secret, with its expiry in the Secret's ``expires_at``, and the refresh token in a Secret that
Smarter creates, ``oauth_refresh_token``. The rest, which is not secret, is :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiOAuth`, in the
MCPClient's ``oauth`` field. Only the app runs the flow. The tool worker receives one call's access token, in its
headers, and never the refresh token (ADR-038).

Every request to the MCP server and its authorization server goes through the same guard as the MCP connection
(:func:`~smarter.apps.backoffice.mcpclient.connection.guarded_http_client`): https, to public addresses only. No token, code,
code verifier or client secret is ever logged.
"""

import base64
import secrets
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Optional, TypeVar
from urllib.parse import quote, urlencode

import httpx2
from cache_results import lazy_cache
from django.utils import timezone
from mcp.client.auth import PKCEParameters
from mcp.client.auth.oauth2 import check_registration_usable
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_oauth_metadata_request,
    extract_resource_metadata_from_www_auth,
    extract_scope_from_www_auth,
    get_client_metadata_scopes,
    handle_auth_metadata_response,
    handle_protected_resource_response,
    validate_metadata_issuer,
)
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from mcp.shared.auth_utils import check_resource_allowed, resource_url_from_server_url
from pydantic import AnyUrl, BaseModel, ConfigDict, ValidationError

from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .connection import USER_AGENT, guarded_http_client, run_sync
from .contract.models import (
    MCPClientApiOAuth,
    MCPClientApiOAuthConfig,
    MCPClientApiOAuthServer,
)
from .exceptions import SmarterMCPClientOAuthError
from .models import MCPAuthType, MCPClient, MCPConnectionStatus

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])

T = TypeVar("T")

CLIENT_NAME = "Smarter"
"""The client name that Smarter registers with an authorization server."""

PENDING_AUTHORIZATIONS_SESSION_KEY = "smarter.apps.backoffice.mcpclient.oauth.pending"
"""The key of the user's Django session that holds the authorizations they started, by ``state``."""

PENDING_TIMEOUT = 600
"""Seconds that the user has to approve an authorization at the authorization server."""

REFRESH_MARGIN = timedelta(seconds=60)
"""An access token that expires within this time is refreshed before it is used."""

REFRESH_LOCK_TIMEOUT = 30
"""Seconds that one process holds the lock of an MCPClient's refresh."""

REFRESH_WAIT = 10.0
"""Seconds that a process waits for another one's refresh of the same MCPClient."""

HTTP_TIMEOUT = 15.0
"""Seconds to wait for the MCP server or its authorization server."""

REFRESH_TOKEN_SECRET_SUFFIX = "_oauth_refresh_token"
"""The end of the name of the Secret that Smarter creates for a refresh token, after the credentials Secret's name."""

CLIENT_SECRET_SECRET_SUFFIX = "_oauth_client_secret"
"""The end of the name of the Secret that Smarter creates for a client secret that registration issued."""


class PendingAuthorization(BaseModel):
    """An authorization that a user started, and that its callback completes.

    It is kept in the user's session.
    """

    model_config = ConfigDict(extra="forbid")

    mcpclient_id: int
    state: str
    code_verifier: str
    redirect_uri: str
    expires_at: float


# ------------------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------------------
def http_client() -> httpx2.AsyncClient:
    """
    Return the http client for the MCP server and its authorization server.

    Every request is checked by the MCP connection's guard. Tests replace this function to fake every request.

    :returns: An httpx2 client.
    """
    timeout = httpx2.Timeout(HTTP_TIMEOUT)
    headers = {"User-Agent": USER_AGENT}
    client = guarded_http_client(headers=headers, timeout=timeout)
    return client


def with_http_client(operation: Callable[[httpx2.AsyncClient], Awaitable[T]]) -> T:
    """
    Run an async operation with an http client, from synchronous code.

    :param operation: A function of the client that returns the coroutine to run.
    :returns: The operation's result.
    """

    async def run() -> T:
        async with http_client() as client:
            result = await operation(client)
            return result

    return run_sync(run)


def oauth_error(message: str, cause: Optional[BaseException] = None) -> SmarterMCPClientOAuthError:
    """
    Return the error for a failed step of the flow.

    The message of the SDK's own errors can quote an authorization server's response, so only its type is added.

    :param message: What failed.
    :param cause: The error that caused it, if any.
    :returns: The error.
    """
    if cause is None:
        return SmarterMCPClientOAuthError(message)
    return SmarterMCPClientOAuthError(f"{message} ({type(cause).__name__})")


def require_oauth2(mcpclient: MCPClient) -> None:
    """
    Refuse an MCPClient whose authType is not oauth2.

    :param mcpclient: The MCPClient.
    :raises SmarterMCPClientOAuthError: If its authType is not oauth2.
    """
    if mcpclient.auth_type != MCPAuthType.OAUTH2:
        raise SmarterMCPClientOAuthError(f"MCPClient {mcpclient.name} doesn't use OAuth: its authType isn't oauth2.")


def own_credentials_secret(mcpclient: MCPClient) -> Secret:
    """
    Return the credentials Secret, which must belong to the MCPClient's owner.

    Smarter writes the access token into it, so it can't be a Secret that another user shared.

    :param mcpclient: The MCPClient.
    :returns: Its credentials Secret.
    :raises SmarterMCPClientOAuthError: If it has none, or if the Secret belongs to someone else.
    """
    secret = mcpclient.credentials
    if secret is None:
        raise SmarterMCPClientOAuthError(f"MCPClient {mcpclient.name} has no credentials Secret.")
    if secret.user_profile_id != mcpclient.user_profile_id:
        raise SmarterMCPClientOAuthError(
            f"MCPClient {mcpclient.name}'s credentials Secret {secret.name} belongs to another user. "
            "Smarter keeps the access token in it, so it must be a Secret of the MCPClient's owner."
        )
    return secret


def write_secret(mcpclient: MCPClient, existing: Optional[Secret], name: str, value: str) -> Secret:
    """
    Write a value into one of the Secrets that Smarter creates for an MCPClient: its refresh token or client secret.

    :param mcpclient: The MCPClient, whose owner owns the Secret.
    :param existing: The Secret that holds the value already, if any.
    :param name: The Secret's name, if it must be created.
    :param value: The value.
    :returns: The Secret.
    :raises SmarterMCPClientOAuthError: If a Secret of that name exists that Smarter didn't create for the MCPClient.
    """
    if existing is None:
        taken = Secret.objects.filter(user_profile_id=mcpclient.user_profile_id, name=name).exists()
        if taken:
            raise SmarterMCPClientOAuthError(
                f"A Secret named {name} already exists. Smarter needs that name for MCPClient {mcpclient.name}: "
                "rename or delete the Secret, and authorize again."
            )
        existing = Secret(name=name, user_profile_id=mcpclient.user_profile_id)
        existing.description = f"Created by Smarter for the OAuth authorization of MCPClient {mcpclient.name}."
    existing.encrypted_value = Secret.encrypt(value)
    existing.save()
    return existing


def expiry_of(token: OAuthToken) -> Optional[datetime]:
    """
    Return when an access token expires.

    :param token: The token response.
    :returns: Its expiry, or None if the server didn't say.
    """
    if token.expires_in is None:
        return None
    expires_at = timezone.now() + timedelta(seconds=int(token.expires_in))
    return expires_at


def store_tokens(mcpclient: MCPClient, token: OAuthToken) -> None:
    """
    Store a token response: the access token in the credentials Secret, and the refresh token, if any, in its own.

    A response without a refresh token keeps the one that the MCPClient has (RFC 6749, section 6).

    :param mcpclient: The MCPClient.
    :param token: The token response.
    """
    credentials = own_credentials_secret(mcpclient)
    credentials.encrypted_value = Secret.encrypt(token.access_token)
    credentials.expires_at = expiry_of(token)
    credentials.save()
    if not token.refresh_token:
        return
    name = f"{credentials.name}{REFRESH_TOKEN_SECRET_SUFFIX}"
    refresh_secret = write_secret(mcpclient, mcpclient.oauth_refresh_token, name, token.refresh_token)
    if mcpclient.oauth_refresh_token_id != refresh_secret.pk:
        # a queryset update: storing a token is not a change of the MCPClient's configuration, which would
        # send post_save and refresh its catalog.
        MCPClient.objects.filter(pk=mcpclient.pk).update(oauth_refresh_token=refresh_secret)
        mcpclient.oauth_refresh_token = refresh_secret


def client_authentication(
    server: MCPClientApiOAuthServer, client_secret: Optional[str], data: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Add Smarter's client authentication to a token request, as the SDK's client does.

    :param server: The authorization server and Smarter's client there.
    :param client_secret: The client secret, if the client has one.
    :param data: The form data.
    :returns: The form data and the headers.
    """
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    method = server.token_endpoint_auth_method
    if method == "client_secret_basic" and client_secret:
        # RFC 6749, section 2.3.1: each part url-encoded, then base64.
        pair = f"{quote(server.client_id, safe='')}:{quote(client_secret, safe='')}"
        encoded = base64.b64encode(pair.encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"
    elif method == "client_secret_post" and client_secret:
        data["client_secret"] = client_secret
    return data, headers


def client_secret_of(mcpclient: MCPClient, server: MCPClientApiOAuthServer) -> Optional[str]:
    """
    Return the client secret of Smarter's client at the authorization server, if it has one.

    :param mcpclient: The MCPClient.
    :param server: The authorization server and Smarter's client there.
    :returns: The client secret, or None.
    :raises SmarterMCPClientOAuthError: If the Secret it names is missing.
    """
    if not server.client_secret:
        return None
    secret = Secret.objects.filter(user_profile_id=mcpclient.user_profile_id, name=server.client_secret).first()
    if secret is None:
        raise SmarterMCPClientOAuthError(
            f"MCPClient {mcpclient.name}'s client secret, the Secret {server.client_secret}, is missing."
        )
    value = secret.get_secret()
    return value


async def request_tokens(client: httpx2.AsyncClient, url: str, data: dict[str, str], headers: dict[str, str]):
    """
    Send a token request, and return the token response.

    :param client: The http client.
    :param url: The token endpoint.
    :param data: The form data.
    :param headers: The headers.
    :returns: The tokens.
    :rtype: OAuthToken
    :raises SmarterMCPClientOAuthError: If the authorization server refuses, or answers with no token.
    """
    response = await client.post(url, data=data, headers=headers)
    if response.status_code != 200:
        error = token_error_code(response)
        raise SmarterMCPClientOAuthError(
            f"The authorization server refused the token request: HTTP {response.status_code} {error}".rstrip()
        )
    try:
        token = OAuthToken.model_validate_json(response.content)
    except ValidationError as e:
        raise oauth_error("The authorization server's token response isn't valid", e) from e
    return token


def token_error_code(response: httpx2.Response) -> str:
    """
    Return the error code of a refused token request (RFC 6749, section 5.2), e.g. ``invalid_grant``.

    Only the code, which is one of a few registered words: the description could quote anything.

    :param response: The response.
    :returns: The code, or an empty string.
    """
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if not isinstance(error, str) or not error.replace("_", "").isalpha():
        return ""
    return error


# ------------------------------------------------------------------------------
# discovery and registration
# ------------------------------------------------------------------------------
async def probe_server(client: httpx2.AsyncClient, endpoint_url: str) -> httpx2.Response:
    """
    Send an MCP initialize request without a token, to read the server's ``WWW-Authenticate`` header.

    :param client: The http client.
    :param endpoint_url: The MCP server's url.
    :returns: The response, a 401 from a server that implements the specification.
    """
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": CLIENT_NAME, "version": "1"},
        },
    }
    headers = {"Accept": "application/json, text/event-stream"}
    response = await client.post(endpoint_url, json=initialize, headers=headers)
    return response


async def protected_resource_metadata(
    client: httpx2.AsyncClient, endpoint_url: str, probe: httpx2.Response
) -> Optional[ProtectedResourceMetadata]:
    """
    Find the MCP server's protected resource metadata (RFC 9728).

    :param client: The http client.
    :param endpoint_url: The MCP server's url.
    :param probe: The server's answer to a request without a token.
    :returns: The metadata, or None if the server publishes none.
    :raises SmarterMCPClientOAuthError: If it names a resource that isn't this server's.
    """
    header_url = None
    if probe.status_code == 401:
        header_url = extract_resource_metadata_from_www_auth(probe)
    for url in build_protected_resource_metadata_discovery_urls(header_url, endpoint_url):
        response = await client.send(create_oauth_metadata_request(url))
        metadata = await handle_protected_resource_response(response)
        if metadata is None:
            continue
        expected = resource_url_from_server_url(endpoint_url)
        if not check_resource_allowed(requested_resource=expected, configured_resource=str(metadata.resource)):
            raise SmarterMCPClientOAuthError(
                f"The MCP server's metadata names the resource {metadata.resource}, which isn't {expected}."
            )
        return metadata
    return None


async def authorization_server_metadata(
    client: httpx2.AsyncClient, endpoint_url: str, resource_metadata: Optional[ProtectedResourceMetadata]
) -> OAuthMetadata:
    """
    Find the authorization server's metadata (RFC 8414), and check its issuer.

    The authorization server is the first that the resource metadata lists, or, for a server of the 2025-03-26
    specification, which publishes no resource metadata, the MCP server's own origin.

    :param client: The http client.
    :param endpoint_url: The MCP server's url.
    :param resource_metadata: The MCP server's resource metadata, if any.
    :returns: The metadata.
    :raises SmarterMCPClientOAuthError: If there is none, or its issuer isn't the server it was found at.
    """
    auth_server_url = None
    if resource_metadata is not None and resource_metadata.authorization_servers:
        auth_server_url = str(resource_metadata.authorization_servers[0])
    for url in build_oauth_authorization_server_metadata_discovery_urls(auth_server_url, endpoint_url):
        response = await client.send(create_oauth_metadata_request(url))
        keep_trying, metadata = await handle_auth_metadata_response(response)
        if metadata is not None:
            expected_issuer = auth_server_url or str(metadata.issuer)
            try:
                validate_metadata_issuer(metadata, expected_issuer)
            except Exception as e:
                raise oauth_error("The authorization server's metadata names another issuer", e) from e
            return metadata
        if not keep_trying:
            break
    raise SmarterMCPClientOAuthError(
        "The MCP server publishes no OAuth metadata, so Smarter can't authorize it. "
        "Put an access token in the credentials Secret instead."
    )


async def register_client(
    client: httpx2.AsyncClient, metadata: OAuthMetadata, redirect_uri: str, scope: Optional[str]
) -> OAuthClientInformationFull:
    """
    Register Smarter as a public client of the authorization server (RFC 7591).

    :param client: The http client.
    :param metadata: The authorization server's metadata.
    :param redirect_uri: The installation's callback url.
    :param scope: The scopes to request.
    :returns: The client's information, with its client id.
    :raises SmarterMCPClientOAuthError: If the server has no registration endpoint, or refuses.
    """
    if metadata.registration_endpoint is None:
        raise SmarterMCPClientOAuthError(
            "The authorization server doesn't support Dynamic Client Registration. Register Smarter there, with "
            f"the redirect url {redirect_uri}, and set spec.config.oauth.clientId."
        )
    client_metadata = OAuthClientMetadata(
        redirect_uris=[AnyUrl(redirect_uri)],
        token_endpoint_auth_method="none",
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        client_name=CLIENT_NAME,
        scope=scope,
    )
    body = client_metadata.model_dump(by_alias=True, mode="json", exclude_none=True)
    response = await client.post(str(metadata.registration_endpoint), json=body)
    if response.status_code not in (200, 201):
        raise SmarterMCPClientOAuthError(
            f"The authorization server refused to register Smarter as a client: HTTP {response.status_code}."
        )
    try:
        information = OAuthClientInformationFull.model_validate_json(response.content)
        check_registration_usable(information)
    except Exception as e:
        raise oauth_error("The authorization server's registration of Smarter can't be used", e) from e
    return information


async def discover_server(
    client: httpx2.AsyncClient, mcpclient: MCPClient, config: MCPClientApiOAuthConfig, redirect_uri: str
) -> tuple[MCPClientApiOAuthServer, Optional[str]]:
    """
    Discover an MCPClient's authorization server, and register Smarter there if the manifest names no client id.

    :param client: The http client.
    :param mcpclient: The MCPClient.
    :param config: Its OAuth settings.
    :param redirect_uri: The installation's callback url.
    :returns: The authorization server, and the client secret that registration issued, if any.
    """
    endpoint_url = str(mcpclient.endpoint_url)
    probe = await probe_server(client, endpoint_url)
    resource_metadata = await protected_resource_metadata(client, endpoint_url, probe)
    metadata = await authorization_server_metadata(client, endpoint_url, resource_metadata)
    scope = config.scope
    if scope is None:
        header_scope = extract_scope_from_www_auth(probe) if probe.status_code == 401 else None
        grant_types = ["authorization_code", "refresh_token"]
        scope = get_client_metadata_scopes(header_scope, resource_metadata, metadata, grant_types)
    resource = resource_url_from_server_url(endpoint_url)
    if resource_metadata is not None:
        resource = str(resource_metadata.resource)
    client_id = config.client_id
    issued_secret = None
    auth_method = "client_secret_basic" if config.client_secret else "none"
    if client_id is None:
        registration = await register_client(client, metadata, redirect_uri, scope)
        client_id = registration.client_id
        issued_secret = registration.client_secret
        auth_method = registration.token_endpoint_auth_method or "none"
    server = MCPClientApiOAuthServer(
        resource=resource,
        issuer=str(metadata.issuer),
        authorization_endpoint=str(metadata.authorization_endpoint),
        token_endpoint=str(metadata.token_endpoint),
        scope=scope,
        client_id=client_id,
        client_secret=config.client_secret,
        token_endpoint_auth_method=auth_method,
        iss_parameter_supported=bool(metadata.authorization_response_iss_parameter_supported),
    )
    return server, issued_secret


def store_issued_client_secret(
    mcpclient: MCPClient, previous: Optional[MCPClientApiOAuthServer], client_secret: str
) -> str:
    """
    Keep a client secret that registration issued, in a Secret that Smarter creates, or in the one it created before.

    :param mcpclient: The MCPClient.
    :param previous: Its authorization server before this authorization, if any.
    :param client_secret: The client secret.
    :returns: The Secret's name.
    """
    credentials_name = own_credentials_secret(mcpclient).name
    name = f"{credentials_name}{CLIENT_SECRET_SECRET_SUFFIX}"
    existing = None
    if previous is not None and previous.client_secret == name:
        existing = Secret.objects.filter(user_profile_id=mcpclient.user_profile_id, name=name).first()
    write_secret(mcpclient, existing, name, client_secret)
    return name


# ------------------------------------------------------------------------------
# the flow
# ------------------------------------------------------------------------------
def start_authorization(mcpclient: MCPClient, redirect_uri: str) -> tuple[str, PendingAuthorization]:
    """
    Start the authorization of an oauth2 MCPClient.

    It discovers the authorization server, registers Smarter there if needed, and saves what it learned in the
    MCPClient's ``oauth`` field. The caller keeps the pending authorization in the user's session, and sends the
    user to the url.

    :param mcpclient: The MCPClient.
    :param redirect_uri: The installation's callback url.
    :returns: The authorization url, and the pending authorization.
    :raises SmarterMCPClientOAuthError: If the MCPClient can't be authorized.
    """
    require_oauth2(mcpclient)
    own_credentials_secret(mcpclient)
    oauth = MCPClientApiOAuth.of(mcpclient)
    server, issued_secret = with_http_client(
        lambda client: discover_server(client, mcpclient, oauth.config, redirect_uri)
    )
    if issued_secret:
        server.client_secret = store_issued_client_secret(mcpclient, oauth.server, issued_secret)
    oauth.server = server
    oauth_value = oauth.model_dump(mode="json")
    MCPClient.objects.filter(pk=mcpclient.pk).update(oauth=oauth_value)
    mcpclient.oauth = oauth_value
    pkce = PKCEParameters.generate()
    state = secrets.token_urlsafe(32)
    parameters = {
        "response_type": "code",
        "client_id": server.client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": pkce.code_challenge,
        "code_challenge_method": "S256",
        "resource": server.resource,
    }
    if server.scope:
        parameters["scope"] = server.scope
    authorization_url = f"{server.authorization_endpoint}?{urlencode(parameters)}"
    pending = PendingAuthorization(
        mcpclient_id=mcpclient.pk,
        state=state,
        code_verifier=pkce.code_verifier,
        redirect_uri=redirect_uri,
        expires_at=time.time() + PENDING_TIMEOUT,
    )
    logger.info("%s: started its OAuth authorization at %s.", mcpclient, server.issuer)
    return authorization_url, pending


def complete_authorization(mcpclient: MCPClient, pending: PendingAuthorization, code: str, iss: Optional[str]) -> None:
    """
    Complete an authorization: exchange the code for tokens, and store them.

    The caller has matched the callback's ``state`` to ``pending``, which it took out of the user's session.

    :param mcpclient: The MCPClient.
    :param pending: The authorization that the user started.
    :param code: The authorization code.
    :param iss: The callback's ``iss`` parameter, if any (RFC 9207).
    :raises SmarterMCPClientOAuthError: If the authorization expired, the issuer doesn't match, or the token request
        fails.
    """
    require_oauth2(mcpclient)
    if pending.expires_at < time.time():
        raise SmarterMCPClientOAuthError("The authorization took too long. Start it again.")
    server = MCPClientApiOAuth.of(mcpclient).server
    if server is None:
        raise SmarterMCPClientOAuthError("The MCPClient's authorization server is unknown. Start it again.")
    if iss is not None and iss != server.issuer:
        raise SmarterMCPClientOAuthError("The authorization came from another issuer than the one Smarter asked.")
    if iss is None and server.iss_parameter_supported:
        raise SmarterMCPClientOAuthError("The authorization didn't say which issuer sent it.")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": pending.redirect_uri,
        "client_id": server.client_id,
        "code_verifier": pending.code_verifier,
        "resource": server.resource,
    }
    client_secret = client_secret_of(mcpclient, server)
    data, headers = client_authentication(server, client_secret, data)
    token = with_http_client(lambda client: request_tokens(client, server.token_endpoint, data, headers))
    store_tokens(mcpclient, token)
    MCPClient.objects.filter(pk=mcpclient.pk).update(status=MCPConnectionStatus.UNCONFIGURED, last_error=None)
    logger.info("%s: authorized at %s.", mcpclient, server.issuer)


def needs_refresh(credentials: Secret) -> bool:
    """
    Whether an access token must be refreshed before it is used.

    :param credentials: The credentials Secret that holds it.
    :returns: True if it expires within :data:`REFRESH_MARGIN`.
    """
    if credentials.expires_at is None:
        return False
    deadline = timezone.now() + REFRESH_MARGIN
    expiring = credentials.expires_at <= deadline
    return expiring


def refresh_lock_key(mcpclient: MCPClient) -> str:
    """
    Return the cache key of the lock of an MCPClient's refresh.

    :param mcpclient: The MCPClient.
    :returns: The key.
    """
    key = f"smarter.apps.backoffice.mcpclient.oauth.refresh:{mcpclient.pk}"
    return key


def refresh(mcpclient: MCPClient, server: MCPClientApiOAuthServer) -> None:
    """
    Refresh an MCPClient's access token, with its refresh token, and store the new tokens.

    A refused refresh token means that the MCPClient must be authorized again: its status becomes ``error``, with
    a ``last_error`` that says so.

    :param mcpclient: The MCPClient.
    :param server: Its authorization server.
    :raises SmarterMCPClientOAuthError: If it has no refresh token, or the refresh fails.
    """
    refresh_secret = mcpclient.oauth_refresh_token
    refresh_token = refresh_secret.get_secret() if refresh_secret else None
    if not refresh_token:
        raise reauthorization_needed(mcpclient, "its access token expired, and it has no refresh token")
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": server.client_id,
        "resource": server.resource,
    }
    client_secret = client_secret_of(mcpclient, server)
    data, headers = client_authentication(server, client_secret, data)
    try:
        token = with_http_client(lambda client: request_tokens(client, server.token_endpoint, data, headers))
    except SmarterMCPClientOAuthError as e:
        raise reauthorization_needed(mcpclient, f"the refresh of its access token failed: {e}") from e
    store_tokens(mcpclient, token)
    logger.info("%s: refreshed its OAuth access token.", mcpclient)


def reauthorization_needed(mcpclient: MCPClient, reason: str) -> SmarterMCPClientOAuthError:
    """
    Record that an MCPClient must be authorized again, and return the error to raise.

    :param mcpclient: The MCPClient.
    :param reason: Why.
    :returns: The error.
    """
    message = f"MCPClient {mcpclient.name} must be authorized again in the console: {reason}."
    MCPClient.objects.filter(pk=mcpclient.pk).update(status=MCPConnectionStatus.ERROR, last_error=message)
    logger.warning("%s: %s", mcpclient, message)
    error = SmarterMCPClientOAuthError(message)
    return error


def wait_for_other_refresh(credentials: Secret) -> Secret:
    """
    Wait for another process's refresh of the same token, and return the credentials Secret as it left it.

    :param credentials: The credentials Secret.
    :returns: The Secret, read again.
    """
    deadline = time.monotonic() + REFRESH_WAIT
    while time.monotonic() < deadline:
        time.sleep(0.25)
        fresh = Secret.objects.get(pk=credentials.pk)
        if not needs_refresh(fresh):
            return fresh
    fresh = Secret.objects.get(pk=credentials.pk)
    return fresh


def current_access_token(mcpclient: MCPClient) -> Optional[str]:
    """
    Return an authorized MCPClient's access token, refreshed first if it expires within :data:`REFRESH_MARGIN`.

    An MCPClient that Smarter never authorized returns None, and sends its credentials Secret as it is, as it did
    before Smarter could authorize: a static token that its owner pasted.

    :param mcpclient: The MCPClient.
    :returns: The access token, or None.
    :raises SmarterMCPClientOAuthError: If the token expired and can't be refreshed.
    """
    if mcpclient.auth_type != MCPAuthType.OAUTH2:
        return None
    server = MCPClientApiOAuth.of(mcpclient).server
    if server is None or mcpclient.credentials is None:
        return None
    credentials = mcpclient.credentials
    if needs_refresh(credentials):
        key = refresh_lock_key(mcpclient)
        if lazy_cache.add(key, True, timeout=REFRESH_LOCK_TIMEOUT):
            try:
                refresh(mcpclient, server)
            finally:
                lazy_cache.delete(key)
            credentials = Secret.objects.get(pk=credentials.pk)
        else:
            credentials = wait_for_other_refresh(credentials)
        mcpclient.credentials = credentials
    token = credentials.get_secret()
    return token


__all__ = [
    "PENDING_AUTHORIZATIONS_SESSION_KEY",
    "PendingAuthorization",
    "complete_authorization",
    "current_access_token",
    "start_authorization",
]
