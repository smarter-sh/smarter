"""
The console's two views of the OAuth authorization of a FileLibraryPlugin whose cloud drive signs in with OAuth.

A FileLibraryPlugin of a drive such as Dropbox or OneDrive reads the drive as the person who authorized it, through
the operator's OAuth app, whose client id and client secret's Secret its manifest names (ADR-040, rule 6). The flow is
the MCPClient's (:mod:`smarter.apps.backoffice.mcpclient.views.oauth`), and shares its helpers
(:mod:`smarter.apps.core.secret.oauth`):

- ``/llm-tools/plugins/<hashed_id>/authorize/``, which the plugin's owner opens, starts the flow and redirects the
  browser to the provider's authorization page.
- ``/llm-tools/oauth/callback/``, the installation's one redirect url for the drives, which the operator registers
  with each OAuth app, completes it, and redirects to the plugin's manifest page, with ``?oauth=authorized`` or
  ``?oauth=failed``.

Both need the user's session, which holds the authorizations they started, by ``state``, until the callback. See
:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`. The plugin's status shows whether it is authorized, and
these two urls.
"""

from typing import Optional
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpRequest, HttpResponseRedirect
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.const import namespace
from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    SmarterCloudDriveOAuthError,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.oauth import (
    PENDING_AUTHORIZATIONS_SESSION_KEY,
    PendingDriveAuthorization,
    complete_authorization,
    start_authorization,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.secret.oauth import remember_authorization, take_authorization
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

AUTHORIZED = "authorized"
"""The ``oauth`` query parameter of the manifest page after a successful authorization."""

FAILED = "failed"
"""The ``oauth`` query parameter of the manifest page after a failed one."""


def platform_url(path: str) -> str:
    """
    Return a path's absolute url on the platform's own host.

    :param path: The path, e.g. ``/llm-tools/oauth/callback/``.
    :returns: e.g. ``https://platform.example.com/llm-tools/oauth/callback/``.
    """
    base_url = smarter_settings.environment_platform_url.rstrip("/")
    url = f"{base_url}{path}"
    return url


def callback_url() -> str:
    """
    Return the installation's redirect url for the cloud drives, which the operator registers with each OAuth app.

    :returns: e.g. ``https://platform.example.com/llm-tools/oauth/callback/``.
    """
    # the url configuration imports this module, so its names are imported when they are needed.
    # pylint: disable=C0415
    from smarter.apps.backoffice.llmtool.urls import PluginReverseNames

    # the plugin's status is also described on a deployed LLMClient's host, whose urlconf has no console pages.
    path = reverse(f"{namespace}:{PluginReverseNames.drive_oauth_callback}", urlconf=settings.ROOT_URLCONF)
    url = platform_url(path)
    return url


def authorize_url(plugin_meta: PluginMeta) -> str:
    """
    Return the url that starts a plugin's authorization, which its owner opens.

    :param plugin_meta: The plugin.
    :returns: e.g. ``https://platform.example.com/llm-tools/plugins/<hashed_id>/authorize/``.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.llmtool.urls import PluginReverseNames

    path = reverse(
        f"{namespace}:{PluginReverseNames.drive_oauth_authorize}",
        kwargs={"hashed_id": plugin_meta.hashed_id},
        urlconf=settings.ROOT_URLCONF,
    )
    url = platform_url(path)
    return url


def manifest_page(plugin_meta: Optional[PluginMeta], outcome: str) -> HttpResponseRedirect:
    """
    Redirect to the plugin's manifest page, or to the list when it is unknown, saying how the authorization ended.

    :param plugin_meta: The plugin, if known.
    :param outcome: :data:`AUTHORIZED` or :data:`FAILED`.
    :returns: The redirect.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.llmtool.urls import PluginReverseNames

    if plugin_meta is None:
        path = reverse(f"{namespace}:{PluginReverseNames.listview}")
    else:
        path = plugin_meta.manifest_url
    query = urlencode({"oauth": outcome})
    response = HttpResponseRedirect(f"{path}?{query}")
    return response


def file_library_data(plugin_meta: PluginMeta) -> Optional[PluginDataFileLibrary]:
    """
    Return a FileLibraryPlugin's configuration, read fresh from the database.

    :param plugin_meta: The plugin.
    :returns: The configuration, or None if the plugin has none.
    """
    queryset = PluginDataFileLibrary.objects.select_related("plugin", "plugin__user_profile__user")
    plugin_data = queryset.filter(plugin=plugin_meta).first()
    return plugin_data


class DriveOAuthAuthorizeView(SmarterAuthenticatedNeverCachedWebView):
    """Start the authorization of a FileLibraryPlugin's cloud drive, and send the browser to its provider."""

    def get(self, request: HttpRequest, *args, hashed_id: str = "", **kwargs) -> HttpResponseRedirect:
        """
        Start the authorization of the plugin that ``hashed_id`` names, if the user may change it.

        :param request: The request.
        :param hashed_id: The plugin's hashed id.
        :returns: A redirect to the provider's authorization page, or to the manifest page if the authorization
            can't start.
        """
        plugin_meta = self.editable_plugin(request, hashed_id)
        if plugin_meta is None:
            logger.warning("no FileLibraryPlugin %s that user %s may authorize.", hashed_id, request.user.pk)
            return manifest_page(None, FAILED)
        plugin_data = file_library_data(plugin_meta)
        if plugin_data is None:
            logger.warning("plugin %s has no configuration to authorize.", plugin_meta.name)
            return manifest_page(plugin_meta, FAILED)
        try:
            authorization_url, pending = start_authorization(plugin_data, callback_url())
        except SmarterCloudDriveOAuthError as e:
            logger.warning("plugin %s: its authorization couldn't start: %s", plugin_meta.name, e)
            return manifest_page(plugin_meta, FAILED)
        remember_authorization(request, PENDING_AUTHORIZATIONS_SESSION_KEY, pending)
        response = HttpResponseRedirect(authorization_url)
        return response

    @staticmethod
    def editable_plugin(request: HttpRequest, hashed_id: str) -> Optional[PluginMeta]:
        """
        Return the FileLibraryPlugin, if the user may change it.

        :param request: The request.
        :param hashed_id: The plugin's hashed id.
        :returns: The plugin, or None.
        """
        try:
            plugin_id = PluginMeta.id_from_hashed_id(hashed_id)
        except (TypeError, ValueError):
            return None
        if plugin_id is None:
            return None
        queryset = PluginMeta.objects.with_ownership_permission_for(request.user)  # type: ignore[attr-defined]
        file_library_class = SAMPluginClasses.FILE_LIBRARY.value
        plugin_meta = queryset.filter(pk=plugin_id, plugin_class=file_library_class).first()
        return plugin_meta


class DriveOAuthCallbackView(SmarterAuthenticatedNeverCachedWebView):
    """Complete an authorization that the user started: the installation's one redirect url for the cloud drives."""

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponseRedirect:
        """
        Exchange the code for tokens, for the authorization that ``state`` names, then show the plugin.

        The authorization is taken out of the session first, so a ``state`` is used once.

        :param request: The request, with the provider's ``code`` and ``state``, or its ``error``.
        :returns: A redirect to the plugin's manifest page.
        """
        state = request.GET.get("state", "")
        value = take_authorization(request, PENDING_AUTHORIZATIONS_SESSION_KEY, state)
        if value is None:
            logger.warning("an OAuth callback for an authorization that user %s didn't start.", request.user.pk)
            return manifest_page(None, FAILED)
        pending = PendingDriveAuthorization.model_validate(value)
        plugin_meta = PluginMeta.objects.filter(pk=pending.plugin_id).first()
        if plugin_meta is None:
            return manifest_page(None, FAILED)
        plugin_data = file_library_data(plugin_meta)
        if plugin_data is None:
            return manifest_page(plugin_meta, FAILED)
        code = request.GET.get("code")
        if not code:
            # only the registered error code (RFC 6749, section 4.1.2.1): its description could hold anything.
            error = request.GET.get("error", "no code")[:64]
            return self.failed(plugin_meta, f"the provider answered {error}")
        try:
            complete_authorization(plugin_data, pending, code)
        except SmarterCloudDriveOAuthError as e:
            return self.failed(plugin_meta, str(e))
        return manifest_page(plugin_meta, AUTHORIZED)

    @staticmethod
    def failed(plugin_meta: PluginMeta, reason: str) -> HttpResponseRedirect:
        """
        Log why an authorization failed, and show the plugin's manifest page.

        :param plugin_meta: The plugin.
        :param reason: Why.
        :returns: The redirect.
        """
        logger.warning("plugin %s: the OAuth authorization failed: %s", plugin_meta.name, reason)
        response = manifest_page(plugin_meta, FAILED)
        return response


__all__ = ["DriveOAuthAuthorizeView", "DriveOAuthCallbackView", "authorize_url", "callback_url"]
