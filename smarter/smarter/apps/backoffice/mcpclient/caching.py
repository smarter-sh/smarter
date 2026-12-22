# pylint: disable=W0613,W0212
"""
Cache management utilities for MCPClient objects.

This module provides functions for efficient type-annotated retrieval and
caching of MCPClient querysets. It includes utilities to:

- Retrieve and cache MCPClients owned by a user profile
- Retrieve and cache MCPClients shared with a user profile
- Retrieve and cache MCPClients available to a user profile (owned or shared)
- Invalidate caches for owned, shared, and available MCPClients
- Invalidate all MCPClient-related caches for a user profile

Functions:

    - get_cached_mcpclients_owned_by_user_profile(user_profile)
    - invalidate_cached_mcpclients_owned_by_user_profile(user_profile)
    - get_cached_mcpclients_shared_with_user_profile(user_profile)
    - invalidate_cached_mcpclients_shared_with_user_profile(user_profile)
    - get_cached_mcpclients_available_to_user_profile(user_profile)
    - invalidate_cached_mcpclients_available_to_user_profile(user_profile)
    - invalidate_all_cached_mcpclients_for_user_profile(user_profile)
    - get_cached_catalog(mcpclient, refresh=False)
    - invalidate_cached_catalog(mcpclient)

MCP server catalogs, i.e. each server's tools, instructions and capabilities, are cached
for the MCPClient's ``cache_ttl`` seconds, so that prompts do not connect to the server
to list its tools. The cache key includes :attr:`MCPClient.fingerprint`, so that changing
how the MCPClient connects, or what it allows, invalidates its catalog. A failure to
connect is cached for :data:`FAILURE_CACHE_TTL` seconds, so that an unreachable server
does not delay every prompt by its timeout.

The results of tool calls that the MCP server marks read-only (its ``readOnlyHint``), and
of resource reads, are cached for ``cache_ttl`` seconds too, by the call and its arguments,
with :func:`smarter.lib.cache.tool_results.cached_tool_call`. Other tools may change
something on every call, so their calls are never cached.

Dependencies:

    - Django ORM
    - cache_results.cache_results
    - smarter.apps.core.account.models.user_profile.UserProfile
    - smarter.apps.backoffice.mcpclient.models.MCPClient
"""

from typing import Callable

from cache_results import cache_results
from django.db import models
from django.utils import timezone

from smarter.apps.backoffice.llmtool.runner import (
    ToolCallLabel,
    current_tool_call_label,
    labeled_tool_calls,
)
from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .connection import MCPServerCatalog, MCPServerConnection, is_tool_allowed
from .exceptions import SmarterMCPClientConnectionError
from .execution import discover_catalog
from .models import MCPClient, MCPConnectionStatus
from .signals import mcpclient_connected, mcpclient_connection_failed

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_mcpclients_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[MCPClient]:
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = MCPClient.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_mcpclients_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[MCPClient]:
    """
    Retrieve the MCPClients owned by the given UserProfile, using caching to optimize performance.

    This function returns a queryset of MCPClient objects that are owned by the specified user profile.
    The results are cached to reduce database queries and improve performance. If the cache is invalidated,
    the queryset is fetched from the database again and re-cached.

    :param user_profile: The user profile whose owned MCPClients should be retrieved.
    :type user_profile: UserProfile

    :returns: A Django queryset containing the MCPClient objects owned by the user.
    :rtype: QuerySet[MCPClient]

    .. code-block:: python

        >>> user_profile = UserProfile.objects.get(pk=1)
        >>> mcpclients = get_cached_mcpclients_owned_by_user_profile(user_profile)
        >>> for bot in mcpclients:
        ...     print(bot.name)

    .. seealso::

        - :func:`invalidate_cached_mcpclients_owned_by_user_profile` - Invalidate the cache for owned MCPClients of a user profile.
    """

    return _get_cached_mcpclients_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_mcpclients_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Drop the cached queryset of MCPClients owned by a user profile.

    The next :func:`get_cached_mcpclients_owned_by_user_profile` call queries the database again.

    :param user_profile: The user profile whose cached queryset is dropped.
    """
    _get_cached_mcpclients_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_mcpclients_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[MCPClient]:
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = MCPClient.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_mcpclients_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[MCPClient]:
    """
    Retrieve the MCPClients shared with the given UserProfile, using caching to optimize performance.

    This function returns a queryset of MCPClient objects that are shared with the specified user profile.
    The results are cached to reduce database queries and improve performance. If the cache is invalidated,
    the queryset is fetched from the database again and re-cached.

    :param user_profile: The user profile whose shared MCPClients should be retrieved.
    :type user_profile: UserProfile
    :returns: A Django queryset containing the MCPClient objects shared with the user.
    :rtype: QuerySet[MCPClient]

    .. code-block:: python

        >>> user_profile = UserProfile.objects.get(pk=1)
        >>> shared_mcpclients = get_cached_mcpclients_shared_with_user_profile(user_profile)
        >>> for bot in shared_mcpclients:
        ...     print(bot.name)

    .. seealso::

        - :func:`invalidate_cached_mcpclients_shared_with_user_profile` - Invalidate the cache for shared MCPClients of a user profile.
    """

    return _get_cached_mcpclients_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_mcpclients_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Drop the cached queryset of MCPClients shared with a user profile.

    The next :func:`get_cached_mcpclients_shared_with_user_profile` call queries the database again.

    :param user_profile: The user profile whose cached queryset is dropped.
    """
    _get_cached_mcpclients_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_mcpclients_available_to_user_profile(user_profile_id) -> models.QuerySet[MCPClient]:
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = MCPClient.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_mcpclients_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[MCPClient]:
    """
    Retrieve the MCPClients available to the given UserProfile, using caching to optimize performance.

    This function returns a queryset of MCPClient objects that are available to the specified user profile,
    which may include both owned and shared MCPClients. The results are cached to reduce database queries
    and improve performance. If the cache is invalidated, the queryset is fetched from the database again
    and re-cached.

    :param user_profile: The user profile whose available MCPClients should be retrieved.
    :type user_profile: UserProfile
    :returns: A Django queryset containing the MCPClient objects available to the user.
    :rtype: QuerySet[MCPClient]

    .. code-block:: python

        >>> user_profile = UserProfile.objects.get(pk=1)
        >>> available_mcpclients = get_cached_mcpclients_available_to_user_profile(user_profile)
        >>> for bot in available_mcpclients:
        ...     print(bot.name)

    .. seealso::

        - :func:`invalidate_cached_mcpclients_available_to_user_profile` - Invalidate the cache for available MCPClients of a user profile.
    """

    return _get_cached_mcpclients_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_mcpclients_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Drop the cached queryset of MCPClients available to (owned or shared) a user profile.

    The next :func:`get_cached_mcpclients_available_to_user_profile` call queries the database again.

    :param user_profile: The user profile whose cached queryset is dropped.
    """
    _get_cached_mcpclients_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_mcpclients_for_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate all cached MCPClient querysets related to the given UserProfile.

    This function invalidates the caches for all MCPClient querysets that are related to the specified user profile,
    including owned, shared, and available MCPClients. This is useful when a change occurs that may
    affect any of these querysets, ensuring that subsequent calls will fetch fresh data from the database.

    :param user_profile: The user profile for which to invalidate cached MCPClient querysets.
    :type user_profile: UserProfile
    :returns: None
    :rtype: None

    .. code-block:: python

        >>> user_profile = UserProfile.objects.get(pk=1)
        >>> invalidate_all_cached_mcpclients_for_user_profile(user_profile)

    .. seealso::

        - :func:`invalidate_cached_mcpclients_owned_by_user_profile` - Invalidate the cache for owned MCPClients of a user profile.
        - :func:`invalidate_cached_mcpclients_shared_with_user_profile` - Invalidate the cache for shared MCPClients of a user profile.
        - :func:`invalidate_cached_mcpclients_available_to_user_profile` - Invalidate the cache for available MCPClients of a user profile.
    """
    invalidate_cached_mcpclients_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_mcpclients_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_mcpclients_available_to_user_profile(user_profile=user_profile)


# -----------------------------------------------------------------------------
# MCP server catalogs
# -----------------------------------------------------------------------------
FAILURE_CACHE_TTL = 60
"""Seconds to remember that an MCP server could not be reached."""


def _invalidate_mcpclient_listview() -> None:
    """Make the MCPClient list's cached pages stale, since update() sends no post_save for its status columns."""
    # pylint: disable=import-outside-toplevel
    from smarter.lib.django.listview import invalidate_listview_cache

    invalidate_listview_cache("MCPClient")


def record_connection(mcpclient: MCPClient, catalog: MCPServerCatalog) -> None:
    """
    Record a successful connection in the MCPClient's status fields.

    The fields are updated with a queryset update, which neither changes ``updated_at``
    nor sends ``post_save``, because this is a status change, not a configuration change.

    :param mcpclient: The MCPClient.
    :param catalog: What the MCP server reported.
    """
    values = {
        "status": MCPConnectionStatus.CONNECTED,
        "protocol_version": (catalog.protocol_version or "")[:16] or None,
        "server_name": (catalog.server_name or "")[:255] or None,
        "server_version": (catalog.server_version or "")[:64] or None,
        "tools": [tool.name for tool in catalog.tools if is_tool_allowed(mcpclient, tool.name)],
        "last_connected_at": timezone.now(),
        "last_error": None,
    }
    MCPClient.objects.filter(pk=mcpclient.pk).update(**values)
    for key, value in values.items():
        setattr(mcpclient, key, value)
    _invalidate_mcpclient_listview()


def record_connection_failure(mcpclient: MCPClient, error: str) -> None:
    """
    Record a failed connection in the MCPClient's status fields.

    :param mcpclient: The MCPClient.
    :param error: A description of the error.
    """
    values = {"status": MCPConnectionStatus.ERROR, "last_error": error[:2000]}
    MCPClient.objects.filter(pk=mcpclient.pk).update(**values)
    for key, value in values.items():
        setattr(mcpclient, key, value)
    _invalidate_mcpclient_listview()


def catalog_call_label(mcpclient: MCPClient, known_failing: bool) -> ToolCallLabel:
    """
    Label the call that lists an MCPClient's catalog, for the tool worker's log.

    A call made inside a labeled tool call, e.g. while a chat calls a tool, keeps that label.

    :param mcpclient: The MCPClient.
    :param known_failing: Whether the MCPClient's last connection failed, so that the tool worker logs another
        failure at INFO.
    :returns: The label.
    """
    current = current_tool_call_label()
    if current is None:
        label = ToolCallLabel(tool=f"{mcpclient.name}:catalog", known_failing=known_failing)
    else:
        label = current.model_copy(update={"known_failing": known_failing})
    return label


def connect(mcpclient: MCPClient) -> MCPServerCatalog:
    """
    Connect to an MCPClient's server, through the tool runner, and return its catalog, without caching.

    The result is recorded in the MCPClient's status fields, and
    :data:`~smarter.apps.backoffice.mcpclient.signals.mcpclient_connected` or
    :data:`~smarter.apps.backoffice.mcpclient.signals.mcpclient_connection_failed` is sent. A failure says whether the
    MCPClient was already failing (``repeated``), so that only the first of a run of failures is a warning.

    :param mcpclient: The MCPClient.
    :returns: The catalog.
    :rtype: MCPServerCatalog
    :raises SmarterMCPClientConnectionError: If the server cannot be reached.
    :raises SmarterMCPClientConfigurationError: If the MCPClient is misconfigured.
    """
    was_failing = mcpclient.status == MCPConnectionStatus.ERROR
    label = catalog_call_label(mcpclient, known_failing=was_failing)
    try:
        # listed through the tool runner, like every connection to the server (ADR-038).
        with labeled_tool_calls(label):
            catalog = discover_catalog(MCPServerConnection(mcpclient))
    except SmarterMCPClientConnectionError as e:
        record_connection_failure(mcpclient, e.message)
        mcpclient_connection_failed.send(
            sender=get_cached_catalog, mcpclient=mcpclient, error=e.message, repeated=was_failing
        )
        raise
    record_connection(mcpclient, catalog)
    # a changed or new tool definition waits for approval from the moment Smarter reads it.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.mcpclient.pins import sync_pins

    sync_pins(mcpclient, catalog)
    mcpclient_connected.send(sender=get_cached_catalog, mcpclient=mcpclient, catalog=catalog)
    return catalog


def cached_catalog_functions(
    mcpclient: MCPClient,
) -> tuple[Callable[[int, str], SmarterDictType], Callable[[int, str], SmarterDictType]]:
    """
    Return the cached functions behind an MCPClient's catalog.

    Both are called with the MCPClient's id and :attr:`MCPClient.fingerprint`, so that
    changing how the MCPClient connects, or what it allows, changes their cache keys.
    Their timeouts come from the MCPClient, and do not affect their cache keys, so the
    functions returned for any instance of an MCPClient share its cache entries.

    - ``get_cached_connection_result`` connects to the server, and caches the catalog,
      or the error, for :data:`FAILURE_CACHE_TTL` seconds, or ``cache_ttl`` if less.
    - ``get_cached_catalog_data`` caches the catalog for ``cache_ttl`` seconds. It
      raises, and so caches nothing, when the connection result is an error.

    :param mcpclient: The MCPClient.
    :returns: ``(get_cached_catalog_data, get_cached_connection_result)``
    """

    @cache_results(timeout=min(FAILURE_CACHE_TTL, mcpclient.cache_ttl))
    def get_cached_connection_result(mcpclient_id: int, fingerprint: str) -> SmarterDictType:
        try:
            return {"catalog": connect(mcpclient).to_dict()}
        except SmarterMCPClientConnectionError as e:
            return {"error": e.message}

    @cache_results(timeout=mcpclient.cache_ttl)
    def get_cached_catalog_data(mcpclient_id: int, fingerprint: str) -> SmarterDictType:
        result = get_cached_connection_result(mcpclient_id, fingerprint)
        if "error" in result:
            # raise rather than return so that a failure is cached for FAILURE_CACHE_TTL seconds only.
            raise SmarterMCPClientConnectionError(result["error"])
        return result["catalog"]

    return get_cached_catalog_data, get_cached_connection_result


def get_cached_catalog(mcpclient: MCPClient, refresh: bool = False) -> MCPServerCatalog:
    """
    Return an MCPClient's catalog: its MCP server's tools, instructions and capabilities.

    The catalog is cached for the MCPClient's ``cache_ttl`` seconds. On a cache miss,
    Smarter connects to the server, records the result in the MCPClient's status fields,
    and sends :data:`~smarter.apps.backoffice.mcpclient.signals.mcpclient_connected` or
    :data:`~smarter.apps.backoffice.mcpclient.signals.mcpclient_connection_failed`.

    :param mcpclient: The MCPClient.
    :param refresh: Connect to the server even if the catalog, or a recent failure, is cached.
    :returns: The catalog.
    :rtype: MCPServerCatalog
    :raises SmarterMCPClientConnectionError: If the server cannot be reached, now or, unless
        ``refresh``, within the last :data:`FAILURE_CACHE_TTL` seconds.
    :raises SmarterMCPClientConfigurationError: If the MCPClient is misconfigured.
    """
    if not mcpclient.cache_ttl:
        return connect(mcpclient)
    if refresh:
        invalidate_cached_catalog(mcpclient)
    get_cached_catalog_data, _ = cached_catalog_functions(mcpclient)
    return MCPServerCatalog.from_dict(get_cached_catalog_data(mcpclient.pk, mcpclient.fingerprint))  # type: ignore[attr-defined]


def invalidate_cached_catalog(mcpclient: MCPClient) -> None:
    """
    Invalidate an MCPClient's cached catalog, and any cached connection failure.

    Catalogs cached under a previous :attr:`MCPClient.fingerprint` are no longer used,
    and expire with their ``cache_ttl``.

    :param mcpclient: The MCPClient.
    """
    for function in cached_catalog_functions(mcpclient):
        function.invalidate(mcpclient.pk, mcpclient.fingerprint)  # type: ignore[attr-defined]
