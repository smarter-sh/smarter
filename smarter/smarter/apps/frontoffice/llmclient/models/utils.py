"""
The cached lookup of the LLMClient that serves a request, and the cached counts of an LLMClient's tools.

The security middleware, the CORS receiver and the prompt helper call :func:`get_cached_llmclient_by_request` to
determine whether a url belongs to an LLMClient.
"""

from typing import Callable, NamedTuple, Optional

from cache_results import cache_results
from django.http import HttpRequest

from smarter.apps.core.account.mixins.request import NAMED_URL_PATHS
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .llmclient import LLMClient
from .llmclient_extension import LLMClientExtensions
from .llmclient_helper import LLMClientHelper
from .llmclient_mcpclient import LLMClientMCPClients
from .llmclient_plugin import LLMClientPlugin
from .llmclient_vectorsearch import LLMClientVectorsearches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])

LLMCLIENT_HOST_PATHS = tuple(f"{path}/" for path in NAMED_URL_PATHS)
"""
The paths of a deployed LLMClient's own host that are resolved without regard to the user, with a trailing slash.

They are the paths of :data:`smarter.apps.core.account.mixins.request.NAMED_URL_PATHS`.
"""


class LLMClientNotResolvedError(Exception):
    """
    No LLMClient serves the request's host and path.

    The cached function raises it, so that a failed lookup is never cached. It doesn't leave this module.
    """


def _llmclient_id_resolver(request: Optional[HttpRequest] = None) -> Callable[[str, str, str], int]:
    """
    Return the cached function that resolves a host and path to the id of the LLMClient that serves them.

    A new function is created for each request, because it needs the request. Its cache key depends only on its module,
    name and arguments, so all instances share one cache, which :func:`invalidate_cached_llmclient_by_hosts` can clear.

    :param request: The request that LLMClientHelper resolves, or None for a function that only clears the cache.
    :returns: The function, which takes the host, path and username.
    """

    # pylint: disable=W0613
    @cache_results()
    def resolve_llmclient_id(host: str, path: str, username: str) -> int:
        """
        Return the id of the LLMClient that serves a host and path.

        Only the id is cached, so that the LLMClient's fields, e.g. ``deployed``, are always read from the database. A
        failed lookup raises an exception and is therefore not cached, so a new host resolves as soon as it is deployed.

        :param host: The request's host. It is part of the cache key, and otherwise unused.
        :param path: The request's path. It is part of the cache key, and otherwise unused.
        :param username: The user's name, because LLMClientHelper resolves some urls, e.g.
            ``/api/v1/cli/prompt/<name>/``, among the user's own LLMClients. It is empty for the host of a deployed
            LLMClient, which doesn't depend on the user.
        :returns: The LLMClient's id.
        :raises LLMClientNotResolvedError: If no LLMClient serves the host and path.
        """
        llmclient = LLMClientHelper(request).llmclient if request is not None else None
        if llmclient is None:
            raise LLMClientNotResolvedError(f"No LLMClient serves {host}{path}")
        logger.debug(
            "resolved and cached llmclient '%s' for %s%s",
            llmclient,
            host,
            path,
        )
        return llmclient.pk

    return resolve_llmclient_id


def _request_host(request: HttpRequest) -> str:
    """
    Return the request's host as the client sent it, in lower case.

    It doesn't call ``request.get_host()``, which raises an exception for a host that isn't allowed.

    :param request: The request.
    :returns: The host, with its port if it has one, or an empty string if the request has none.
    """
    host = request.META.get("HTTP_HOST")
    if not host:
        host = request.META.get("SERVER_NAME")
    if not host:
        host = ""
    host = str(host)
    return host.strip().lower()


def _cache_args(request: HttpRequest) -> tuple[str, str, str]:
    """
    Return the arguments of the cached function for a request, which are its cache key.

    :param request: The request.
    :returns: The host, the path and the username. The username is empty for an anonymous user, and for a path in
        :data:`LLMCLIENT_HOST_PATHS`.
    """
    host = _request_host(request)
    path = request.path
    if path in LLMCLIENT_HOST_PATHS:
        return host, path, ""
    user = getattr(request, "user", None)
    username = ""
    if getattr(user, "is_authenticated", False):
        username = getattr(user, "username", "")
        if not username:
            username = ""
        username = str(username)
    return host, path, username


def get_cached_llmclient_by_request(request: HttpRequest) -> Optional[LLMClient]:
    """
    Return the LLMClient that serves the request's host and path.

    :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientHelper` resolves it, and the LLMClient's id is cached by
    host, path and user. The key omits the scheme and the query string, and also the user for a path in
    :data:`LLMCLIENT_HOST_PATHS`, so that the entries of an LLMClient's own hosts can be cleared
    (:func:`invalidate_cached_llmclient_by_hosts`).

    The LLMClient itself is read from the database on each call. If it was deleted, the request is resolved again. A
    failed lookup isn't cached.

    .. code-block:: python

        llmclient = get_cached_llmclient_by_request(request)
        if llmclient is not None:
            print(llmclient.url)

    :param request: The request.
    :returns: The LLMClient, with its owner loaded, or None if the request isn't for an LLMClient.
    """
    if not request:
        return None
    resolver = _llmclient_id_resolver(request)
    args = _cache_args(request)
    for attempt in range(2):
        try:
            llmclient_id = resolver(*args)
        except LLMClientNotResolvedError:
            return None
        # its owner's profile, account and user too, which the chat session reads.
        llmclient = (
            LLMClient.objects.filter(pk=llmclient_id)
            .select_related("user_profile__account", "user_profile__user")
            .first()
        )
        if llmclient is not None or attempt:
            return llmclient
        # the cached LLMClient was deleted: resolve again.
        resolver.invalidate(*args)  # type: ignore[attr-defined]
    return None


def invalidate_cached_llmclient_by_hosts(llmclient: LLMClient) -> None:
    """
    Clear the cached lookups of an LLMClient's own hosts, e.g. after it is saved or deleted.

    The hosts are its default host, the host of its default url, which is different in local Docker, and its custom
    host. A host that can't be determined is skipped.

    :param llmclient: The LLMClient.
    """
    resolver = _llmclient_id_resolver()
    hosts = set()
    for attribute in ("default_host", "default_url_host", "custom_host"):
        try:
            host = getattr(llmclient, attribute)
        # pylint: disable=broad-exception-caught
        except Exception:
            host = None
        if host:
            hosts.add(str(host).lower())
    for host in hosts:
        for path in LLMCLIENT_HOST_PATHS:
            resolver.invalidate(host, path, "")  # type: ignore[attr-defined]


class LLMClientToolCounts(NamedTuple):
    """The number of tools of each kind that an LLMClient offers the LLM."""

    extensions: int
    """The number of Extensions."""

    plugins: int
    """The number of plugins."""

    mcpclients: int
    """The number of MCPClients."""

    vectorsearches: int = 0
    """The number of Vectorsearches."""

    @property
    def total(self) -> int:
        """The sum of the counts."""
        return self.extensions + self.plugins + self.mcpclients + self.vectorsearches


@cache_results(timeout=smarter_settings.subsystem_cache_llm_client_expiration)
def get_cached_llmclient_tool_counts(llmclient_id: int) -> LLMClientToolCounts:
    """
    Count the Extensions, plugins, MCPClients and Vectorsearches of an LLMClient.

    Smarter Chat's configuration API returns these counts on every page load. They are therefore counted in the database
    rather than from serialized tools, and cached until a tool is added or removed
    (:func:`invalidate_cached_llmclient_tool_counts`). A tool with an empty name isn't counted, as in
    :meth:`smarter.apps.frontoffice.llmclient.serializers.LLMClientSerializer.get_tools`.

    .. code-block:: python

        counts = get_cached_llmclient_tool_counts(llmclient.id)
        print(counts.total)

    :param llmclient_id: The LLMClient's id.
    :returns: The counts.
    """
    return LLMClientToolCounts(
        extensions=LLMClientExtensions.objects.filter(llmclient_id=llmclient_id).exclude(extension__slug="").count(),
        plugins=LLMClientPlugin.objects.filter(llmclient_id=llmclient_id).exclude(plugin_meta__name="").count(),
        mcpclients=LLMClientMCPClients.objects.filter(llmclient_id=llmclient_id).exclude(mcpclient__name="").count(),
        vectorsearches=LLMClientVectorsearches.objects.filter(llmclient_id=llmclient_id)
        .exclude(vectorsearch__name="")
        .count(),
    )


def invalidate_cached_llmclient_tool_counts(llmclient_id: Optional[int]) -> None:
    """
    Clear the cached tool counts of an LLMClient, after a tool was added or removed.

    :param llmclient_id: The LLMClient's id. If it is None, nothing happens.
    """
    if llmclient_id is not None:
        get_cached_llmclient_tool_counts.invalidate(llmclient_id)  # type: ignore[attr-defined]


__all__ = [
    "LLMCLIENT_HOST_PATHS",
    "LLMClientNotResolvedError",
    "LLMClientToolCounts",
    "get_cached_llmclient_by_request",
    "get_cached_llmclient_tool_counts",
    "invalidate_cached_llmclient_by_hosts",
    "invalidate_cached_llmclient_tool_counts",
]
