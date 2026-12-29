"""
The signal receivers of the mcpclient app.

- When an MCPClient is saved, its catalog is refreshed in a worker. When it is deleted, its cached catalog and the
  Secret of its OAuth refresh token are deleted with it.
- Each signal of :mod:`smarter.apps.backoffice.mcpclient.signals` is logged, with the MCPClient's name, never with a
  tool's arguments or result.
- The cached MCPClient and Secret lists of the web console are invalidated when the rows that they show change.

:meth:`SmarterAppConfig.ready() <smarter.apps.core.platform.app_config.SmarterAppConfig.ready>` imports the module,
which connects the receivers.
"""

# pylint: disable=W0613,C0115

from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver
from smarter_types import SAMKinds

from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .caching import invalidate_cached_catalog
from .models import MCPClient, MCPToolPin
from .signals import (
    mcpclient_called,
    mcpclient_connected,
    mcpclient_connection_failed,
    mcpclient_resource_read,
    mcpclient_tool_called,
    mcpclient_tool_failed,
    mcpclient_tool_pin_pending,
    mcpclient_tool_responded,
)
from .tasks.queue import queue_refresh_mcpclient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])


@receiver(post_save, sender=MCPClient)
def mcpclient_saved(sender, instance: MCPClient, created: bool, **kwargs):
    """
    Log the MCPClient's name and id, and queue the refresh of its catalog for when the transaction commits.

    Its serialized fields are not logged: they include the owner's user profile, whose email address is personal data.
    Status updates are made with queryset updates, which do not send ``post_save``, so this runs only when the
    MCPClient's configuration is saved.

    :param sender: The model class.
    :param instance: The MCPClient that was saved.
    :param created: Whether it is new.
    """
    action = "created" if created else "updated"
    logger.info("%s %s (id %s)", action, instance, instance.pk)
    queue_refresh_mcpclient(instance)


@receiver(pre_delete, sender=MCPClient)
def mcpclient_deleted(sender, instance: MCPClient, **kwargs):
    """
    Log the MCPClient, and invalidate its cached catalog.

    :param sender: The model class.
    :param instance: The MCPClient being deleted.
    """
    logger.info("%s", instance)
    invalidate_cached_catalog(instance)


@receiver(post_delete, sender=MCPClient)
def mcpclient_refresh_token_deleted(sender, instance: MCPClient, **kwargs):
    """
    Delete the Secret of a deleted MCPClient's OAuth refresh token, which Smarter created for it (issue #1289).

    The credentials Secret stays: the manifest's author created it, and may use it elsewhere.

    :param sender: The model class.
    :param instance: The deleted MCPClient.
    """
    if instance.oauth_refresh_token_id is None:
        return
    Secret.objects.filter(pk=instance.oauth_refresh_token_id).delete()


@receiver(mcpclient_called, dispatch_uid="mcpclient_called")
def handle_mcpclient_called(sender, mcpclient: MCPClient, **kwargs):
    """
    Log a request to an MCPClient's api, at DEBUG.

    :param sender: The class that sent the signal, an MCPClient api view.
    :param mcpclient: The MCPClient that the request reads or changes.
    :param kwargs: The other signal arguments: ``request``, ``args`` and ``kwargs`` (unused).
    """
    logger.debug("called %s (id %s)", mcpclient, mcpclient.pk)


@receiver(mcpclient_connected, dispatch_uid="mcpclient_connected")
def handle_mcpclient_connected(sender, mcpclient: MCPClient, catalog, **kwargs):
    """
    Log a successful connection to an MCP server.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param catalog: The server's catalog: its name, version, protocol version and tools.
    """
    logger.info(
        "%s connected to %s %s, protocol %s, %s tools",
        mcpclient.name,
        catalog.server_name,
        catalog.server_version,
        catalog.protocol_version,
        len(catalog.tools),
    )


@receiver(mcpclient_connection_failed, dispatch_uid="mcpclient_connection_failed")
def handle_mcpclient_connection_failed(sender, mcpclient: MCPClient, error: str, repeated: bool = False, **kwargs):
    """
    Log a failed connection to an MCP server: a warning when the MCPClient begins failing, else INFO.

    The hourly refresh reconnects to every active MCPClient, so a server that stays unreachable would warn
    every hour (issue #1211). Its status already tells its owner, so only the first failure of a run warns.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param error: The error.
    :param repeated: Whether the MCPClient's last connection had failed too.
    """
    level = logging.WARNING
    if repeated:
        level = logging.INFO
    logger.log(
        level,
        "%s: %s",
        mcpclient.name,
        error,
    )


@receiver(mcpclient_tool_called, dispatch_uid="mcpclient_tool_called")
def handle_mcpclient_tool_called(sender, mcpclient: MCPClient, tool_name: str, arguments: SmarterDictType, **kwargs):
    """
    Log a tool call, without its arguments, which may contain a person's data.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param tool_name: The tool's name.
    :param arguments: The call's arguments (unused).
    """
    logger.info(
        "%s %s",
        mcpclient.name,
        tool_name,
    )


@receiver(mcpclient_tool_responded, dispatch_uid="mcpclient_tool_responded")
def handle_mcpclient_tool_responded(
    sender, mcpclient: MCPClient, tool_name: str, is_error: bool, characters: int, cached: bool = False, **kwargs
):
    """
    Log a tool's result, without its content.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param tool_name: The tool's name.
    :param is_error: True if the tool reported an error.
    :param characters: The length of the result.
    :param cached: True if the result came from the cache.
    """
    logger.info(
        "%s %s is_error: %s characters: %s cached: %s",
        mcpclient.name,
        tool_name,
        is_error,
        characters,
        cached,
    )


@receiver(mcpclient_tool_failed, dispatch_uid="mcpclient_tool_failed")
def handle_mcpclient_tool_failed(sender, mcpclient: MCPClient, tool_name: str, error: str, **kwargs):
    """
    Log a failed tool call, as a warning.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param tool_name: The tool's name.
    :param error: The error.
    """
    logger.warning(
        "%s %s failed: %s",
        mcpclient.name,
        tool_name,
        error,
    )


@receiver(mcpclient_tool_pin_pending, dispatch_uid="mcpclient_tool_pin_pending")
def handle_mcpclient_tool_pin_pending(sender, mcpclient: MCPClient, pin: MCPToolPin, **kwargs):
    """
    Log a changed or new tool definition, or server instructions, that awaits the owner's approval, as a warning.

    The LLM isn't offered the tool, or the instructions, until the owner approves the definition, so the owner must
    act. The definition itself is not logged: it is the server's text, and may be long. See
    :mod:`smarter.apps.backoffice.mcpclient.pins`.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param pin: The pending definition.
    """
    logger.warning(
        "%s: a new definition of %s awaits approval (pin %s)",
        mcpclient.name,
        pin.name or "the server's instructions",
        pin.pk,
    )


@receiver(mcpclient_resource_read, dispatch_uid="mcpclient_resource_read")
def handle_mcpclient_resource_read(
    sender, mcpclient: MCPClient, uri: str, characters: int, cached: bool = False, **kwargs
):
    """
    Log a resource read, with the scheme of its URI, but without the rest of the URI or the resource's content.

    The path of a URI can say what a person asked for.

    :param sender: The signal's sender.
    :param mcpclient: The MCPClient.
    :param uri: The resource's URI.
    :param characters: The length of the resource's content.
    :param cached: True if the content came from the cache.
    """
    # "docs://test/readme".partition(":") is ("docs", ":", "//test/readme"). Without a colon, the separator is empty.
    scheme, separator, _ = uri.partition(":")
    if not separator:
        scheme = "schemeless"
    logger.info(
        "%s read a %s resource characters: %s cached: %s",
        mcpclient.name,
        scheme,
        characters,
        cached,
    )


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("MCPClient", "mcpclient.MCPClient", "llmclient.LLMClientMCPClients")
# the Secret list shows whether a Secret is in use, which depends on this app's resources.
connect_listview_cache(SAMKinds.SECRET.value, "mcpclient.MCPClient")
