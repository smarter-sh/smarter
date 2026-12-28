# pylint: disable=W0613
"""
Logs WebsearchPlugin searches and page reads.

The arguments of a call are logged by name and length, and its response by its length, because both can hold personal
data. The signals are in :mod:`smarter.apps.backoffice.llmtool.signals.websearch`.
"""

from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.common.utils import mask_url_paths
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..signals.websearch import (
    websearch_failed,
    websearch_fetched,
    websearch_searched,
)
from .utils import response_characters

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING])


@receiver(websearch_searched, dispatch_uid="websearch_searched")
def handle_websearch_searched(sender, plugin: PluginBase, query: str, provider: str, result_count: int, **kwargs):
    """
    Log, at INFO, that a plugin searched the web, with its query's length.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param query: The search query.
    :param provider: The web search API, e.g. ``brave``.
    :param result_count: How many results the search returned.
    :param kwargs: The signal's other arguments, of which ``cached`` are logged.
    """
    logger.info(
        "%s query characters: %s provider: %s results: %s cached: %s",
        plugin.name,
        response_characters(query),
        provider,
        result_count,
        kwargs.get("cached"),
    )


@receiver(websearch_fetched, dispatch_uid="websearch_fetched")
def handle_websearch_fetched(sender, plugin: PluginBase, url: str, **kwargs):
    """
    Log, at INFO, that a plugin read a web page, with its website and length.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param url: The URL.
    :param kwargs: The signal's other arguments, of which ``final_url``, ``characters``, ``truncated``, ``cached`` are
        logged.
    """
    logger.info(
        "%s url: %s final_url: %s characters: %s truncated: %s cached: %s",
        plugin.name,
        mask_url_paths(url),
        mask_url_paths(kwargs.get("final_url")),
        kwargs.get("characters"),
        kwargs.get("truncated"),
        kwargs.get("cached"),
    )


@receiver(websearch_failed, dispatch_uid="websearch_failed")
def handle_websearch_failed(sender, plugin: PluginBase, operation: str, target: str, error: str, **kwargs):
    """
    Log, at WARNING, that a plugin's search or page read failed, and why.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param operation: What failed, e.g. ``search`` or ``fetch``.
    :param target: The query or URL that failed, which is not logged.
    :param error: Why it failed.
    """
    logger.warning(
        "%s %s failed: %s",
        plugin.name,
        operation,
        mask_url_paths(error),
    )
