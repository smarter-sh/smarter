"""
OAuth 2.0 tokens kept in Smarter Secrets: what every resource that Smarter authorizes with OAuth shares (ADR-033).

Two kinds of resources run the authorization code flow with PKCE, and keep the tokens it returns: an oauth2
MCPClient (:mod:`smarter.apps.backoffice.mcpclient.oauth`), whose authorization server Smarter discovers, and a
FileLibraryPlugin of Dropbox or OneDrive (:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`), whose
provider's endpoints are fixed. They differ in how they find the endpoints, and agree on everything else, which is
here:

- **The pending authorization.** :class:`PendingAuthorization` is what the user's Django session keeps between the
  Authorize action and the callback: the random ``state``, the PKCE code verifier and the redirect url. Each resource
  subclasses it with the id of what it authorizes, and keeps its own session key, through
  :func:`remember_authorization` and :func:`take_authorization`. A ``state`` is taken out of the session when the
  callback reads it, so it is used once.
- **The token request.** :func:`client_authentication` adds the client's credentials to a token request, and
  :func:`token_from_response` reads the authorization server's answer into the MCP SDK's
  :class:`~mcp.shared.auth.OAuthToken`, quoting only the registered error code of a refusal (RFC 6749, section 5.2),
  never its description.
- **The token storage.** Tokens are Secrets of the resource's owner, Fernet-encrypted like every Secret.
  :func:`write_owned_secret` writes a value into one that Smarter created, or creates it, and refuses a name that
  another Secret of the owner holds. :func:`expiry_of` turns ``expires_in`` into the Secret's ``expires_at``.
- **The refresh lock.** :func:`refreshed_secret` returns a Secret of an access token as it is, or refreshed first
  when it expires within :data:`REFRESH_MARGIN`. A cache lock keeps two processes from spending one refresh token
  twice: the second waits for the first one's token.

The callers send the http requests themselves: an MCPClient through its guarded async client, a drive through its
sync client. No token, code, code verifier or client secret is ever logged.

.. code-block:: python

    from smarter.apps.core.secret.oauth import refreshed_secret

    credentials = refreshed_secret(credentials, lock_key, lambda: refresh(resource))
    access_token = credentials.get_secret()
"""

import base64
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import quote

import httpx2
from cache_results import lazy_cache
from django.http import HttpRequest
from django.utils import timezone
from mcp.shared.auth import OAuthToken
from pydantic import BaseModel, ConfigDict, ValidationError

from smarter.common.exceptions import SmarterException
from smarter.lib.typing import SmarterDictType

from .models import Secret

PENDING_TIMEOUT = 600
"""Seconds that the user has to approve an authorization at the authorization server."""

REFRESH_MARGIN = timedelta(seconds=60)
"""An access token that expires within this time is refreshed before it is used."""

REFRESH_LOCK_TIMEOUT = 30
"""Seconds that one process holds the lock of a refresh."""

REFRESH_WAIT = 10.0
"""Seconds that a process waits for another one's refresh of the same token."""

CLIENT_SECRET_BASIC = "client_secret_basic"
"""Token endpoint authentication with HTTP Basic: the client id and secret in the Authorization header."""

CLIENT_SECRET_POST = "client_secret_post"
"""Token endpoint authentication with the client id and secret in the form data."""


class SmarterOAuthError(SmarterException):
    """An OAuth authorization can't start or complete, or its access token can't be refreshed."""

    @property
    def get_formatted_err_message(self):
        """The heading of this error's message."""
        return "Smarter OAuth error"


class PendingAuthorization(BaseModel):
    """
    An authorization that a user started, and that its callback completes.

    It is kept in the user's session, by its ``state``. A subclass adds the id of what it authorizes.
    """

    model_config = ConfigDict(extra="forbid")

    state: str
    code_verifier: str
    redirect_uri: str
    expires_at: float

    @property
    def expired(self) -> bool:
        """Whether the user took longer than :data:`PENDING_TIMEOUT` to approve it."""
        now = time.time()
        has_expired = self.expires_at < now
        return has_expired


def pending_expiry() -> float:
    """
    Return when an authorization that starts now expires.

    :returns: A Unix time, :data:`PENDING_TIMEOUT` seconds from now.
    """
    expires_at = time.time() + PENDING_TIMEOUT
    return expires_at


# ------------------------------------------------------------------------------
# the user's session
# ------------------------------------------------------------------------------
def pending_authorizations(request: HttpRequest, session_key: str) -> SmarterDictType:
    """
    Return the authorizations that the user started and that haven't expired, by ``state``.

    :param request: The request.
    :param session_key: The key of the session that holds them, one per kind of resource.
    :returns: Each pending authorization, as a dict.
    """
    stored = request.session.get(session_key) or {}
    now = time.time()
    pending = {}
    for state, value in stored.items():
        if not isinstance(value, dict):
            continue
        if value.get("expires_at", 0) > now:
            pending[state] = value
    return pending


def remember_authorization(request: HttpRequest, session_key: str, pending: PendingAuthorization) -> None:
    """
    Keep an authorization that the user started in their session, until its callback.

    :param request: The request.
    :param session_key: The key of the session that holds them.
    :param pending: The authorization.
    """
    stored = pending_authorizations(request, session_key)
    stored[pending.state] = pending.model_dump(mode="json")
    request.session[session_key] = stored


def take_authorization(request: HttpRequest, session_key: str, state: str) -> Optional[SmarterDictType]:
    """
    Take an authorization out of the user's session, so that its ``state`` is used once.

    :param request: The callback's request.
    :param session_key: The key of the session that holds them.
    :param state: The callback's ``state``.
    :returns: The authorization, as a dict, or None if the user didn't start it, or it expired.
    """
    stored = pending_authorizations(request, session_key)
    value = stored.pop(state, None)
    request.session[session_key] = stored
    return value


# ------------------------------------------------------------------------------
# the token request
# ------------------------------------------------------------------------------
def client_authentication(
    method: str, client_id: str, client_secret: Optional[str], data: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Add a client's authentication to a token request, as the MCP SDK's client does.

    :param method: How the client authenticates at the token endpoint: :data:`CLIENT_SECRET_BASIC`,
        :data:`CLIENT_SECRET_POST`, or ``none`` for a public client.
    :param client_id: The client id.
    :param client_secret: The client secret, if the client has one.
    :param data: The form data.
    :returns: The form data and the headers.
    """
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    if method == CLIENT_SECRET_BASIC and client_secret:
        # RFC 6749, section 2.3.1: each part url-encoded, then base64.
        pair = f"{quote(client_id, safe='')}:{quote(client_secret, safe='')}"
        encoded = base64.b64encode(pair.encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"
    elif method == CLIENT_SECRET_POST and client_secret:
        data["client_secret"] = client_secret
    return data, headers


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
    if not isinstance(error, str):
        return ""
    # a registered code is letters and underscores, e.g. invalid_grant.
    if not error.replace("_", "").isalpha():
        return ""
    return error


def token_from_response(
    response: httpx2.Response, error_class: type[SmarterOAuthError] = SmarterOAuthError
) -> OAuthToken:
    """
    Read an authorization server's answer to a token request.

    :param response: The response.
    :param error_class: The error to raise, the caller's own subclass of :class:`SmarterOAuthError`.
    :returns: The tokens.
    :raises SmarterOAuthError: If the server refused, or answered with no token.
    """
    if response.status_code != 200:
        error = token_error_code(response)
        message = f"The authorization server refused the token request: HTTP {response.status_code} {error}"
        raise error_class(message.rstrip())
    try:
        token = OAuthToken.model_validate_json(response.content)
    except ValidationError as e:
        # the validation error can quote the response, so only its type is added.
        raise error_class(f"The authorization server's token response isn't valid ({type(e).__name__})") from e
    return token


# ------------------------------------------------------------------------------
# the token storage
# ------------------------------------------------------------------------------
def expiry_of(token: OAuthToken) -> Optional[datetime]:
    """
    Return when an access token expires.

    :param token: The token response.
    :returns: Its expiry, or None if the server didn't say.
    """
    if token.expires_in is None:
        return None
    lifetime = timedelta(seconds=int(token.expires_in))
    expires_at = timezone.now() + lifetime
    return expires_at


def write_owned_secret(
    user_profile_id: int,
    existing: Optional[Secret],
    name: str,
    value: str,
    description: str,
    expires_at: Optional[datetime] = None,
    error_class: type[SmarterOAuthError] = SmarterOAuthError,
) -> Secret:
    """
    Write a value into a Secret that Smarter created for a resource's owner, or create it.

    :param user_profile_id: The id of the resource's owner, who owns the Secret.
    :param existing: The Secret that holds the value already, if any.
    :param name: The Secret's name, if it must be created.
    :param value: The value, e.g. a refresh token.
    :param description: The new Secret's description, which says what created it.
    :param expires_at: When the value expires, e.g. an access token's expiry, or None.
    :param error_class: The error to raise, the caller's own subclass of :class:`SmarterOAuthError`.
    :returns: The Secret.
    :raises SmarterOAuthError: If a Secret of that name exists that Smarter didn't create for the resource.
    """
    secret = existing
    if secret is None:
        taken = Secret.objects.filter(user_profile_id=user_profile_id, name=name).exists()
        if taken:
            raise error_class(
                f"A Secret named {name} already exists. Smarter needs that name: rename or delete the Secret, "
                "and authorize again."
            )
        secret = Secret(name=name, user_profile_id=user_profile_id)
        secret.description = description
    secret.encrypted_value = Secret.encrypt(value)
    secret.expires_at = expires_at
    secret.save()
    return secret


# ------------------------------------------------------------------------------
# the refresh lock
# ------------------------------------------------------------------------------
def needs_refresh(secret: Secret) -> bool:
    """
    Whether an access token must be refreshed before it is used.

    :param secret: The Secret that holds it.
    :returns: True if it expires within :data:`REFRESH_MARGIN`.
    """
    if secret.expires_at is None:
        return False
    deadline = timezone.now() + REFRESH_MARGIN
    expiring = secret.expires_at <= deadline
    return expiring


def wait_for_other_refresh(secret: Secret) -> Secret:
    """
    Wait for another process's refresh of the same token, and return the Secret as it left it.

    :param secret: The Secret of the access token.
    :returns: The Secret, read again.
    """
    deadline = time.monotonic() + REFRESH_WAIT
    while time.monotonic() < deadline:
        time.sleep(0.25)
        fresh = Secret.objects.get(pk=secret.pk)
        if not needs_refresh(fresh):
            return fresh
    fresh = Secret.objects.get(pk=secret.pk)
    return fresh


def refreshed_secret(secret: Secret, lock_key: str, refresh: Callable[[], None]) -> Secret:
    """
    Return the Secret of an access token, refreshed first if it expires within :data:`REFRESH_MARGIN`.

    One process refreshes, under a cache lock named ``lock_key``; another that finds the lock taken waits for its
    token, and spends no refresh token.

    :param secret: The Secret of the access token.
    :param lock_key: The cache key of the lock, one per resource.
    :param refresh: A function that refreshes the token and stores it in ``secret``. It raises when it can't.
    :returns: The Secret, as it is now.
    """
    if not needs_refresh(secret):
        return secret
    acquired = lazy_cache.add(lock_key, True, timeout=REFRESH_LOCK_TIMEOUT)
    if not acquired:
        waited = wait_for_other_refresh(secret)
        return waited
    try:
        refresh()
    finally:
        lazy_cache.delete(lock_key)
    fresh = Secret.objects.get(pk=secret.pk)
    return fresh


__all__ = [
    "CLIENT_SECRET_BASIC",
    "CLIENT_SECRET_POST",
    "PENDING_TIMEOUT",
    "REFRESH_MARGIN",
    "PendingAuthorization",
    "SmarterOAuthError",
    "client_authentication",
    "expiry_of",
    "needs_refresh",
    "pending_authorizations",
    "pending_expiry",
    "refreshed_secret",
    "remember_authorization",
    "take_authorization",
    "token_from_response",
    "write_owned_secret",
]
