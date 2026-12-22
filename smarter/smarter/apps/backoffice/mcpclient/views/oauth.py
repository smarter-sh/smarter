"""
The console's two views of an oauth2 MCPClient's OAuth authorization (issue #1289).

- ``/mcpclient/mcpclients/<hashed_id>/authorize/``, which the console's Authorize action opens, starts the flow and
  redirects the browser to the MCP server's authorization server.
- ``/mcpclient/oauth/callback/``, the installation's one redirect url, which every authorization server sends the
  user back to, completes it, and redirects to the MCPClient's manifest page, with ``?oauth=authorized`` or
  ``?oauth=failed``.

Both need the user's session, which holds the authorizations they started, by ``state``, until the callback. See
:mod:`smarter.apps.backoffice.mcpclient.oauth`.
"""

import time
from typing import Optional
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponseRedirect

from smarter.apps.backoffice.mcpclient.const import namespace
from smarter.apps.backoffice.mcpclient.exceptions import SmarterMCPClientOAuthError
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.oauth import (
    PENDING_AUTHORIZATIONS_SESSION_KEY,
    PendingAuthorization,
    complete_authorization,
    start_authorization,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])

AUTHORIZED = "authorized"
"""The ``oauth`` query parameter of the manifest page after a successful authorization."""

FAILED = "failed"
"""The ``oauth`` query parameter of the manifest page after a failed one."""


def callback_url() -> str:
    """
    Return the installation's redirect url, which Smarter registers with every authorization server.

    :returns: e.g. ``https://platform.example.com/mcpclient/oauth/callback/``.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames

    path = reverse(f"{namespace}:{MCPClientReverseNames.oauth_callback}")
    url = f"{smarter_settings.environment_platform_url.rstrip('/')}{path}"
    return url


def manifest_page(mcpclient: Optional[MCPClient], outcome: str) -> HttpResponseRedirect:
    """
    Redirect to the MCPClient's manifest page, or to the list when it is unknown, saying how the authorization ended.

    :param mcpclient: The MCPClient, if known.
    :param outcome: :data:`AUTHORIZED` or :data:`FAILED`.
    :returns: The redirect.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames

    if mcpclient is None:
        path = reverse(f"{namespace}:{MCPClientReverseNames.listview}")
    else:
        path = reverse(f"{namespace}:{MCPClientReverseNames.detailview}", kwargs={"hashed_id": mcpclient.hashed_id})
    query = urlencode({"oauth": outcome})
    response = HttpResponseRedirect(f"{path}?{query}")
    return response


def pending_authorizations(request: HttpRequest) -> SmarterDictType:
    """
    Return the authorizations that the user started and that haven't expired, by ``state``.

    :param request: The request.
    :returns: Each pending authorization, as a dict.
    """
    stored = request.session.get(PENDING_AUTHORIZATIONS_SESSION_KEY) or {}
    now = time.time()
    pending = {}
    for state, value in stored.items():
        if isinstance(value, dict) and value.get("expires_at", 0) > now:
            pending[state] = value
    return pending


class MCPClientOAuthAuthorizeView(SmarterAuthenticatedNeverCachedWebView):
    """Start an oauth2 MCPClient's authorization, and send the browser to its authorization server."""

    def get(self, request: HttpRequest, *args, hashed_id: str = "", **kwargs) -> HttpResponseRedirect:
        """
        Start the authorization of the MCPClient that ``hashed_id`` names, if the user may change it.

        :param request: The request.
        :param hashed_id: The MCPClient's hashed id.
        :returns: A redirect to the authorization server, or to the manifest page if the authorization can't start.
        """
        mcpclient = self.editable_mcpclient(request, hashed_id)
        if mcpclient is None:
            logger.warning("no MCPClient %s that user %s may authorize.", hashed_id, request.user.pk)
            return manifest_page(None, FAILED)
        try:
            authorization_url, pending = start_authorization(mcpclient, callback_url())
        except SmarterMCPClientOAuthError as e:
            MCPClient.objects.filter(pk=mcpclient.pk).update(last_error=str(e))
            logger.warning("%s: its authorization couldn't start: %s", mcpclient, e)
            return manifest_page(mcpclient, FAILED)
        stored = pending_authorizations(request)
        stored[pending.state] = pending.model_dump(mode="json")
        request.session[PENDING_AUTHORIZATIONS_SESSION_KEY] = stored
        response = HttpResponseRedirect(authorization_url)
        return response

    @staticmethod
    def editable_mcpclient(request: HttpRequest, hashed_id: str) -> Optional[MCPClient]:
        """
        Return the MCPClient, if the user may change it.

        :param request: The request.
        :param hashed_id: The MCPClient's hashed id.
        :returns: The MCPClient, or None.
        """
        try:
            mcpclient_id = MCPClient.id_from_hashed_id(hashed_id)
        except (TypeError, ValueError):
            return None
        queryset = MCPClient.objects.with_ownership_permission_for(request.user)  # type: ignore[attr-defined]
        mcpclient = queryset.select_related("credentials", "oauth_refresh_token").filter(pk=mcpclient_id).first()
        return mcpclient


class MCPClientOAuthCallbackView(SmarterAuthenticatedNeverCachedWebView):
    """Complete an authorization that the user started: the installation's one OAuth redirect url."""

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponseRedirect:
        """
        Exchange the code for tokens, for the authorization that ``state`` names, then show the MCPClient.

        The authorization is taken out of the session first, so a ``state`` is used once.

        :param request: The request, with the authorization server's ``code``, ``state``, and maybe ``iss`` or
            ``error``.
        :returns: A redirect to the MCPClient's manifest page.
        """
        state = request.GET.get("state", "")
        stored = pending_authorizations(request)
        value = stored.pop(state, None)
        request.session[PENDING_AUTHORIZATIONS_SESSION_KEY] = stored
        if value is None:
            logger.warning("an OAuth callback for an authorization that user %s didn't start.", request.user.pk)
            return manifest_page(None, FAILED)
        pending = PendingAuthorization.model_validate(value)
        queryset = MCPClient.objects.select_related("credentials", "oauth_refresh_token")
        mcpclient = queryset.filter(pk=pending.mcpclient_id).first()
        if mcpclient is None:
            return manifest_page(None, FAILED)
        code = request.GET.get("code")
        if not code:
            # only the registered error code (RFC 6749, section 4.1.2.1): its description could hold anything.
            error = request.GET.get("error", "no code")[:64]
            return self.failed(mcpclient, f"the authorization server answered {error}")
        try:
            complete_authorization(mcpclient, pending, code, request.GET.get("iss"))
        except SmarterMCPClientOAuthError as e:
            return self.failed(mcpclient, str(e))
        return manifest_page(mcpclient, AUTHORIZED)

    @staticmethod
    def failed(mcpclient: MCPClient, reason: str) -> HttpResponseRedirect:
        """
        Record why an authorization failed, in the MCPClient's ``last_error``, and show its manifest page.

        :param mcpclient: The MCPClient.
        :param reason: Why.
        :returns: The redirect.
        """
        message = f"The OAuth authorization failed: {reason}"
        MCPClient.objects.filter(pk=mcpclient.pk).update(last_error=message)
        logger.warning("%s: %s", mcpclient, message)
        response = manifest_page(mcpclient, FAILED)
        return response


__all__ = ["MCPClientOAuthAuthorizeView", "MCPClientOAuthCallbackView", "callback_url"]
