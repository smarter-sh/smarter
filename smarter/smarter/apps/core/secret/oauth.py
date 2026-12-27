"""
OAuth: the parts of the OAuth 2.0 authorization code flow that Smarter's resources share (ADR-033).

A user can authorize Smarter to access another service on their behalf, without giving Smarter a password. The service
returns an access token, which expires, and usually a refresh token, with which Smarter obtains a new access token.
Smarter stores both as Secrets of the resource's owner.

Two kinds of resources run the flow, with PKCE. They differ only in how they find the authorization server's
endpoints:

- An oauth2 **MCPClient** discovers them (:mod:`smarter.apps.backoffice.mcpclient.oauth`).
- A **FileLibraryPlugin** for Dropbox or OneDrive uses its provider's fixed endpoints
  (:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`).

**What it provides**

- **The pending authorization**: :class:`PendingAuthorization` contains what Smarter must remember between the
  Authorize action and the callback. :func:`remember_authorization` stores it in the user's Django session, and
  :func:`take_authorization` retrieves it. Each kind of resource has a subclass and a session key of its own.
- **The token request**: :func:`client_authentication` adds the client's credentials to the request, and
  :func:`token_from_response` parses the response into an :class:`~mcp.shared.auth.OAuthToken`.
- **The token storage**: :func:`write_owned_secret` saves a token in a Secret, and :func:`expiry_of` computes the
  Secret's ``expires_at``.
- **The refresh**: :func:`refreshed_secret` returns an access token's Secret, and refreshes the token first if it is
  about to expire.

The callers send the HTTP requests themselves: an MCPClient with its guarded asynchronous client, and a drive with its
synchronous client.

**How it works**

1. The user clicks Authorize. The resource creates a :class:`PendingAuthorization` with a random ``state``, calls
   :func:`remember_authorization`, and redirects the user to the authorization server.
2. The user approves, and the server redirects to the callback. :func:`take_authorization` returns the pending
   authorization that matches the ``state``, and removes it from the session.
3. The resource exchanges the code for tokens, and saves each with :func:`write_owned_secret`.
4. Before each use, the resource obtains a current access token:

   .. code-block:: python

      from smarter.apps.core.secret.oauth import refreshed_secret

      credentials = refreshed_secret(credentials, lock_key, lambda: refresh(resource))
      access_token = credentials.get_secret()

**Security**

- A ``state`` can be used once, and expires after :data:`PENDING_TIMEOUT` seconds.
- No token, code, code verifier or client secret is ever logged. An error message quotes only the registered error
  code of a refusal (RFC 6749, section 5.2), never its description.
- A cache lock prevents two processes from using the same refresh token at the same time. The second waits for the
  first one's token.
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
    """
    Raised when an OAuth authorization cannot start or complete, or an access token cannot be refreshed.

    The functions of this module that raise it accept an ``error_class``, with which a caller substitutes its own
    subclass, so that the caller's error handling applies. The subclasses are the MCPClient's
    ``SmarterMCPClientOAuthError`` and the cloud drives' ``SmarterCloudDriveOAuthError``.

    The message is suitable for the user. It contains no token, and nothing that the authorization server wrote except
    a registered error code.
    """

    @property
    def get_formatted_err_message(self):
        """
        Return the heading of this error's message.

        :returns: ``Smarter OAuth error``.
        """
        return "Smarter OAuth error"


class PendingAuthorization(BaseModel):
    """
    An authorization that a user has started, and that the authorization server's callback will complete.

    It is created when the user clicks Authorize, and is stored in the user's Django session, under its ``state``, by
    ``remember_authorization()``. The callback retrieves it with ``take_authorization()``, which proves that the same
    user started the authorization. A subclass adds the id of the resource that is being authorized.

    **Fields**

    - ``state``: the random value that the authorization server returns to the callback, unchanged.
    - ``code_verifier``: the PKCE code verifier, which the token request must include. It is secret.
    - ``redirect_uri``: the callback's URL. The token request must repeat it exactly.
    - ``expires_at``: the Unix time after which the callback is refused, as ``pending_expiry()`` computes it.
    """

    model_config = ConfigDict(extra="forbid")

    state: str
    code_verifier: str
    redirect_uri: str
    expires_at: float

    @property
    def expired(self) -> bool:
        """
        Whether the user took longer than :data:`PENDING_TIMEOUT` seconds to approve the authorization.

        :returns: True if the authorization has expired.
        """
        now = time.time()
        has_expired = self.expires_at < now
        return has_expired


def pending_expiry() -> float:
    """
    Return the time at which an authorization that starts now expires.

    :returns: A Unix time, :data:`PENDING_TIMEOUT` seconds from now.
    """
    expires_at = time.time() + PENDING_TIMEOUT
    return expires_at


# ------------------------------------------------------------------------------
# the user's session
# ------------------------------------------------------------------------------
def pending_authorizations(request: HttpRequest, session_key: str) -> SmarterDictType:
    """
    Return the authorizations that the user has started and that have not expired.

    :param request: The request, whose session contains the authorizations.
    :param session_key: The session key of the kind of resource.
    :returns: The authorizations, each as a dict, keyed by ``state``.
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
    Store an authorization in the user's session, until its callback.

    Expired authorizations are removed from the session at the same time.

    :param request: The request.
    :param session_key: The session key of the kind of resource.
    :param pending: The authorization.
    """
    stored = pending_authorizations(request, session_key)
    stored[pending.state] = pending.model_dump(mode="json")
    request.session[session_key] = stored


def take_authorization(request: HttpRequest, session_key: str, state: str) -> Optional[SmarterDictType]:
    """
    Remove an authorization from the user's session, and return it, so that its ``state`` can be used only once.

    :param request: The callback's request.
    :param session_key: The session key of the kind of resource.
    :param state: The ``state`` that the callback received.
    :returns: The authorization, as a dict, or None if this user did not start it, or it has expired.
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
    Add a client's authentication to a token request, in the same way as the MCP SDK's client.

    :param method: The client's authentication method at the token endpoint: :data:`CLIENT_SECRET_BASIC`,
        :data:`CLIENT_SECRET_POST`, or ``none`` for a public client.
    :param client_id: The client id.
    :param client_secret: The client secret, or None if the client has none.
    :param data: The form data of the request. With :data:`CLIENT_SECRET_POST`, the client secret is added to this
        dict.
    :returns: The form data, and the HTTP headers.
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

    Only the code is returned, because it is one of a few registered words. The description, which is free text, could
    quote a credential.

    :param response: The response of the token endpoint.
    :returns: The code, or an empty string if the response has none, or one that contains anything but letters and
        underscores.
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
    Parse an authorization server's response to a token request.

    :param response: The response.
    :param error_class: The exception to raise, which is the caller's own subclass of :class:`SmarterOAuthError`.
    :returns: The tokens.
    :raises SmarterOAuthError: If the status is not ``200``, or the response is not a valid token response.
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
    Return the time at which an access token expires.

    :param token: The token response.
    :returns: The time, or None if the server did not state the token's lifetime.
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
    Save a value in the Secret that Smarter manages for a resource, or create that Secret.

    An existing Secret keeps its name and description. A new one is not created if the owner already has a Secret of
    that name, because overwriting it would destroy a credential that belongs to something else.

    :param user_profile_id: The id of the resource's owner, who also owns the Secret.
    :param existing: The Secret that already contains the previous value, or None.
    :param name: The name of a new Secret.
    :param value: The plain text, e.g. a refresh token.
    :param description: The description of a new Secret, which should state what created it.
    :param expires_at: The time at which the value expires, or None if it does not.
    :param error_class: The exception to raise, which is the caller's own subclass of :class:`SmarterOAuthError`.
    :returns: The saved Secret.
    :raises SmarterOAuthError: If ``existing`` is None, and the owner already has a Secret of that name.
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
    Return whether an access token must be refreshed before it is used.

    :param secret: The Secret that contains the access token.
    :returns: True if the token has expired, or expires within :data:`REFRESH_MARGIN`. False if its expiry is unknown.
    """
    if secret.expires_at is None:
        return False
    deadline = timezone.now() + REFRESH_MARGIN
    expiring = secret.expires_at <= deadline
    return expiring


def wait_for_other_refresh(secret: Secret) -> Secret:
    """
    Wait until another process has refreshed the token, for at most :data:`REFRESH_WAIT` seconds.

    The function blocks, and reads the Secret from the database four times per second.

    :param secret: The Secret that contains the access token.
    :returns: The Secret, as it is in the database now. If the wait timed out, its token may still be expired.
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
    Return the Secret of an access token, after refreshing the token if it expires within :data:`REFRESH_MARGIN`.

    Only one process refreshes a token at a time, because an authorization server may accept a refresh token only
    once. A process that finds the lock taken waits for the other's token (:func:`wait_for_other_refresh`).

    :param secret: The Secret that contains the access token.
    :param lock_key: The cache key of the lock, which must be unique to the resource.
    :param refresh: A function that obtains a new token, and saves it in ``secret``. An exception that it raises is
        passed on to the caller, after the lock is released.
    :returns: The Secret, as it is in the database now.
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
