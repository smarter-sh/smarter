"""
OAuth 2.0 authorization of a FileLibraryPlugin of a cloud drive that signs in with OAuth, e.g. Dropbox (ADR-040, rule 6).

A person with access to the plugin's folder authorizes Smarter to read it, through the operator's own OAuth app at
the provider, e.g. Dropbox or Microsoft Entra ID, whose client id the manifest names, with the Smarter Secret of its
client secret. The provider's endpoints are fixed and well known, so there is no discovery and no dynamic
registration, unlike an MCPClient's (:mod:`smarter.apps.backoffice.mcpclient.oauth`): each drive's
:class:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive` class returns them from its
``oauth_endpoints()``, so a new drive that signs in with OAuth needs nothing here.

1. :func:`start_authorization` returns the provider's authorization url, with a PKCE code challenge (S256), a random
   ``state`` and the drive's scopes, e.g. ``files.metadata.read files.content.read`` and an offline refresh token for
   Dropbox. The caller keeps the pending authorization in the user's session.
2. The person approves at the provider, which redirects to the platform's callback url, ``/llm-tools/oauth/callback/``.
   :func:`complete_authorization` exchanges the code, with the code verifier and the client secret, for tokens.
3. :func:`current_access_token` returns the access token before each request to the drive, and refreshes it first
   when it is about to expire, under a cache lock.

The tokens are two Smarter Secrets of the plugin's owner that Smarter creates, named after the plugin, and the
plugin's ``oauth_access_token`` and ``oauth_refresh_token`` point to them. The pending authorization, the token
request, the storage and the refresh lock are those of :mod:`smarter.apps.core.secret.oauth`, which MCPClient uses
too. No token, code, code verifier or client secret is ever logged.
"""

import secrets
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlencode

from mcp.client.auth import PKCEParameters
from mcp.shared.auth import OAuthToken
from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.oauth import (
    CLIENT_SECRET_POST,
    PendingAuthorization,
    client_authentication,
    expiry_of,
    pending_expiry,
    refreshed_secret,
    token_from_response,
    write_owned_secret,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .exceptions import SmarterCloudDriveError, SmarterCloudDriveOAuthError

if TYPE_CHECKING:
    from .base import CloudDrive

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class DriveOAuthEndpoints(BaseModel):
    """A cloud drive's provider's fixed OAuth endpoints and scopes: no discovery, and no dynamic registration."""

    model_config = ConfigDict(frozen=True)

    authorization_endpoint: str
    token_endpoint: str
    scope: str
    authorization_parameters: dict[str, str] = Field(
        default_factory=dict,
        description="Further parameters of the authorization url, e.g. Dropbox's token_access_type=offline.",
    )
    refresh_with_scope: bool = Field(
        default=False,
        description="Whether a refresh request repeats the scopes, which Microsoft's identity platform requires.",
    )


PENDING_AUTHORIZATIONS_SESSION_KEY = "smarter.apps.backoffice.llmtool.plugin.file.drives.oauth.pending"
"""The key of the user's Django session that holds the drive authorizations they started, by ``state``."""

ACCESS_TOKEN_SECRET_SUFFIX = "_file_library_access_token"
"""The end of the name of the Secret that Smarter creates for a plugin's access token, after the plugin's name."""

REFRESH_TOKEN_SECRET_SUFFIX = "_file_library_refresh_token"
"""The end of the name of the Secret that Smarter creates for a plugin's refresh token, after the plugin's name."""


class PendingDriveAuthorization(PendingAuthorization):
    """
    A FileLibraryPlugin's authorization that a user started, and that its callback completes.

    It is kept in the user's session. See :class:`smarter.apps.core.secret.oauth.PendingAuthorization`.
    """

    plugin_id: int


def oauth_drive(plugin_data: PluginDataFileLibrary) -> "CloudDrive":
    """
    Return the cloud drive that a plugin reads, which must sign in with OAuth.

    :param plugin_data: The plugin's configuration.
    :returns: Its drive.
    :raises SmarterCloudDriveOAuthError: If the plugin's source isn't a drive that signs in with OAuth.
    """
    drive_class = plugin_data.drive_class
    if drive_class is None or not drive_class.authorizes_with_oauth:
        raise SmarterCloudDriveOAuthError(
            f"plugin {plugin_data.plugin.name} reads {plugin_data.source}, which isn't authorized with OAuth."
        )
    drive = drive_class(plugin_data)
    return drive


def endpoints_of(plugin_data: PluginDataFileLibrary) -> DriveOAuthEndpoints:
    """
    Return the OAuth endpoints of a plugin's drive, from its :class:`CloudDrive` class.

    :param plugin_data: The plugin's configuration.
    :returns: The provider's endpoints and scopes.
    :raises SmarterCloudDriveOAuthError: If the plugin's source isn't a drive that signs in with OAuth.
    """
    drive = oauth_drive(plugin_data)
    endpoints = drive.oauth_endpoints(plugin_data)
    if endpoints is None:
        raise SmarterCloudDriveOAuthError(f"{drive.name} has no OAuth endpoints.")
    return endpoints


def token_request(plugin_data: PluginDataFileLibrary, data: dict[str, str]) -> OAuthToken:
    """
    Send a token request to the plugin's provider, with the OAuth app's client id and secret, and return the tokens.

    :param plugin_data: The plugin's configuration.
    :param data: The form data, without the client's credentials.
    :returns: The tokens.
    :raises SmarterCloudDriveOAuthError: If the client secret can't be read, or the provider refuses.
    """
    endpoints = endpoints_of(plugin_data)
    drive = oauth_drive(plugin_data)
    try:
        client_secret = drive.owner_secret(plugin_data.oauth_client_secret_secret_name, "client secret")
    except SmarterCloudDriveError as e:
        raise SmarterCloudDriveOAuthError(str(e)) from e
    data["client_id"] = plugin_data.oauth_client_id
    data, headers = client_authentication(CLIENT_SECRET_POST, plugin_data.oauth_client_id, client_secret, data)
    with drive.http_client() as client:
        response = client.post(endpoints.token_endpoint, data=data, headers=headers)
    token = token_from_response(response, SmarterCloudDriveOAuthError)
    return token


def store_tokens(plugin_data: PluginDataFileLibrary, token: OAuthToken) -> None:
    """
    Store a token response in the plugin's two Secrets, creating them the first time.

    A response without a refresh token, e.g. Dropbox's answer to a refresh, keeps the one that the plugin has.

    :param plugin_data: The plugin's configuration.
    :param token: The token response.
    :raises SmarterCloudDriveOAuthError: If a Secret of the name that Smarter needs exists already.
    """
    plugin_meta = plugin_data.plugin
    owner_id = plugin_meta.user_profile_id
    description = f"Created by Smarter for the OAuth authorization of FileLibraryPlugin {plugin_meta.name}."
    access_secret = write_owned_secret(
        owner_id,
        plugin_data.oauth_access_token,
        f"{plugin_meta.name}{ACCESS_TOKEN_SECRET_SUFFIX}",
        token.access_token,
        description,
        expires_at=expiry_of(token),
        error_class=SmarterCloudDriveOAuthError,
    )
    refresh_secret = plugin_data.oauth_refresh_token
    if token.refresh_token:
        refresh_secret = write_owned_secret(
            owner_id,
            refresh_secret,
            f"{plugin_meta.name}{REFRESH_TOKEN_SECRET_SUFFIX}",
            token.refresh_token,
            description,
            error_class=SmarterCloudDriveOAuthError,
        )
    # a queryset update: storing a token is not a change of the plugin's configuration.
    PluginDataFileLibrary.objects.filter(pk=plugin_data.pk).update(
        oauth_access_token=access_secret, oauth_refresh_token=refresh_secret
    )
    plugin_data.oauth_access_token = access_secret
    plugin_data.oauth_refresh_token = refresh_secret
    PluginDataFileLibrary.get_cached_object(invalidate=True, plugin=plugin_meta)


def start_authorization(plugin_data: PluginDataFileLibrary, redirect_uri: str) -> tuple[str, PendingDriveAuthorization]:
    """
    Start the authorization of a plugin of a drive that signs in with OAuth.

    :param plugin_data: The plugin's configuration.
    :param redirect_uri: The platform's callback url, which the operator registered with the OAuth app.
    :returns: The provider's authorization url, to which the caller sends the user, and the pending authorization,
        which the caller keeps in the user's session.
    :raises SmarterCloudDriveOAuthError: If the plugin's source isn't authorized with OAuth.
    """
    endpoints = endpoints_of(plugin_data)
    pkce = PKCEParameters.generate()
    pending = PendingDriveAuthorization(
        plugin_id=plugin_data.plugin_id,
        state=new_state(),
        code_verifier=pkce.code_verifier,
        redirect_uri=redirect_uri,
        expires_at=pending_expiry(),
    )
    parameters = {
        "response_type": "code",
        "client_id": plugin_data.oauth_client_id,
        "redirect_uri": redirect_uri,
        "state": pending.state,
        "code_challenge": pkce.code_challenge,
        "code_challenge_method": "S256",
        "scope": endpoints.scope,
        **endpoints.authorization_parameters,
    }
    query = urlencode(parameters)
    authorization_url = f"{endpoints.authorization_endpoint}?{query}"
    logger.info("plugin %s: started its OAuth authorization at %s.", plugin_data.plugin.name, plugin_data.source)
    return authorization_url, pending


def new_state() -> str:
    """
    Return a new random ``state`` for an authorization, which its callback must return.

    :returns: 43 url-safe characters.
    """
    state = secrets.token_urlsafe(32)
    return state


def complete_authorization(plugin_data: PluginDataFileLibrary, pending: PendingDriveAuthorization, code: str) -> None:
    """
    Complete an authorization: exchange the code for tokens, and store them.

    The caller has matched the callback's ``state`` to ``pending``, which it took out of the user's session.

    :param plugin_data: The plugin's configuration.
    :param pending: The authorization that the user started.
    :param code: The authorization code.
    :raises SmarterCloudDriveOAuthError: If the authorization expired, or the token request fails.
    """
    if pending.expired:
        raise SmarterCloudDriveOAuthError("The authorization took too long. Start it again.")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": pending.redirect_uri,
        "code_verifier": pending.code_verifier,
    }
    token = token_request(plugin_data, data)
    if not token.refresh_token:
        raise SmarterCloudDriveOAuthError(
            f"{plugin_data.source} issued no refresh token, so the plugin would stop working within hours. Check that "
            "the OAuth app may issue one, then authorize again."
        )
    store_tokens(plugin_data, token)
    logger.info("plugin %s: authorized at %s.", plugin_data.plugin.name, plugin_data.source)


def refresh_lock_key(plugin_data: PluginDataFileLibrary) -> str:
    """
    Return the cache key of the lock of a plugin's refresh.

    :param plugin_data: The plugin's configuration.
    :returns: The key.
    """
    key = f"smarter.apps.backoffice.llmtool.plugin.file.drives.oauth.refresh:{plugin_data.pk}"
    return key


def refresh(plugin_data: PluginDataFileLibrary) -> None:
    """
    Refresh a plugin's access token, with its refresh token, and store the new tokens.

    :param plugin_data: The plugin's configuration, read fresh from the database.
    :raises SmarterCloudDriveOAuthError: If it has no refresh token that can be read, or the provider refuses it: the
        plugin must be authorized again.
    """
    refresh_secret = plugin_data.oauth_refresh_token
    refresh_token = None
    if refresh_secret is not None:
        try:
            refresh_token = refresh_secret.get_secret()
        except SmarterValueError:
            # a Secret that can't be decrypted, e.g. after the platform's encryption key changed.
            refresh_token = None
    if not refresh_token:
        raise reauthorization_needed(plugin_data, "it has no refresh token")
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token}
    endpoints = endpoints_of(plugin_data)
    if endpoints.refresh_with_scope:
        data["scope"] = endpoints.scope
    try:
        token = token_request(plugin_data, data)
    except SmarterCloudDriveOAuthError as e:
        raise reauthorization_needed(plugin_data, f"the refresh of its access token failed: {e}") from e
    store_tokens(plugin_data, token)
    logger.info("plugin %s: refreshed its OAuth access token.", plugin_data.plugin.name)


def reauthorization_needed(plugin_data: PluginDataFileLibrary, reason: str) -> SmarterCloudDriveOAuthError:
    """
    Log that a plugin must be authorized again, and return the error to raise.

    :param plugin_data: The plugin's configuration.
    :param reason: Why.
    :returns: The error.
    """
    message = f"plugin {plugin_data.plugin.name} must be authorized again in the console: {reason}."
    logger.warning("%s", message)
    error = SmarterCloudDriveOAuthError(message)
    return error


def stored_tokens(plugin_data: PluginDataFileLibrary) -> PluginDataFileLibrary:
    """
    Read a plugin's configuration again, with its token Secrets, from the database rather than the cache.

    The cached configuration may predate an authorization or a refresh.

    :param plugin_data: The plugin's configuration.
    :returns: Its row, as it is now.
    """
    queryset = PluginDataFileLibrary.objects.select_related("plugin", "oauth_access_token", "oauth_refresh_token")
    fresh = queryset.get(pk=plugin_data.pk)
    return fresh


def current_access_token(plugin_data: PluginDataFileLibrary) -> str:
    """
    Return the access token of a plugin of a drive that signs in with OAuth, refreshed first if it is about to expire.

    The refresh runs under a lock: see :func:`smarter.apps.core.secret.oauth.refreshed_secret`.

    :param plugin_data: The plugin's configuration.
    :returns: The access token, which is never logged.
    :raises SmarterCloudDriveOAuthError: If the plugin was never authorized, or its token can't be refreshed.
    """
    fresh = stored_tokens(plugin_data)
    access_secret: Optional[Secret] = fresh.oauth_access_token
    if access_secret is None or fresh.oauth_refresh_token_id is None:
        raise SmarterCloudDriveOAuthError(
            f"plugin {fresh.plugin.name} isn't authorized: authorize it in the console, from its Authorize link."
        )
    key = refresh_lock_key(fresh)
    current = refreshed_secret(access_secret, key, lambda: refresh(fresh))
    token = current.get_secret()
    if not token:
        raise SmarterCloudDriveOAuthError(f"plugin {fresh.plugin.name}'s access token can't be read.")
    return token


__all__ = [
    "PENDING_AUTHORIZATIONS_SESSION_KEY",
    "PendingDriveAuthorization",
    "complete_authorization",
    "current_access_token",
    "start_authorization",
]
