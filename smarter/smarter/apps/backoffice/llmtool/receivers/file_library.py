# pylint: disable=W0613
"""
Logs FileLibraryPlugin tool calls.

The arguments of a call are logged by name and length, and its response by its length, because both can hold personal
data. The signals are in :mod:`smarter.apps.backoffice.llmtool.signals.file_library`.
"""

from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.llmtool.signals.file_library import (
    file_library_plugin_authenticated,
    file_library_plugin_authentication_failed,
    file_library_plugin_failed,
    file_library_plugin_request_completed,
    file_library_plugin_request_started,
    file_library_plugin_responded,
)
from smarter.common.utils import mask_url_paths
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .utils import argument_lengths, response_characters

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING])


@receiver(file_library_plugin_request_started, dispatch_uid="file_library_plugin_request_started")
def handle_file_library_plugin_request_started(sender, plugin: PluginBase, function_args=None, **kwargs):
    """
    Log, at INFO, that a tool call began, with its arguments' names and lengths.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param function_args: The arguments that the LLM called the tool with, whose names and lengths are logged.
    """
    logger.info(
        "%s function_args: %s",
        plugin.name,
        argument_lengths(function_args),
    )


@receiver(file_library_plugin_authenticated, dispatch_uid="file_library_plugin_authenticated")
def handle_file_library_plugin_authenticated(sender, plugin: PluginBase, **kwargs):
    """
    Log, at INFO, that the plugin's credentials were accepted.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param kwargs: The signal's other arguments, of which ``provider`` are logged.
    """
    logger.info(
        "%s provider: %s",
        plugin.name,
        kwargs.get("provider"),
    )


@receiver(file_library_plugin_authentication_failed, dispatch_uid="file_library_plugin_authentication_failed")
def handle_file_library_plugin_authentication_failed(sender, plugin: PluginBase, error: str, **kwargs):
    """
    Log, at WARNING, that the plugin's credentials were refused, and why.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param error: Why it failed.
    :param kwargs: The signal's other arguments, of which ``provider`` are logged.
    """
    logger.warning(
        "%s provider: %s error: %s",
        plugin.name,
        kwargs.get("provider"),
        error,
    )


@receiver(file_library_plugin_responded, dispatch_uid="file_library_plugin_responded")
def handle_file_library_plugin_responded(sender, plugin: PluginBase, response=None, cached: bool = False, **kwargs):
    """
    Log, at INFO, that a tool call returned a response, with its length, and whether it came from the cache.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param response: The response, whose length in characters is logged.
    :param cached: Whether the response was served from the cache.
    :param kwargs: The signal's other arguments, of which the length of ``query`` is logged.
    """
    logger.info(
        "%s query characters: %s characters: %s cached: %s",
        plugin.name,
        response_characters(kwargs.get("query")),
        response_characters(response),
        cached,
    )


@receiver(file_library_plugin_failed, dispatch_uid="file_library_plugin_failed")
def handle_file_library_plugin_failed(sender, plugin: PluginBase, error: str, **kwargs):
    """
    Log, at WARNING, that a tool call failed, and why.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param error: Why it failed.
    """
    logger.warning("%s failed: %s", plugin.name, mask_url_paths(error))


@receiver(file_library_plugin_request_completed, dispatch_uid="file_library_plugin_request_completed")
def handle_file_library_plugin_request_completed(sender, plugin: PluginBase, success: bool, duration: float, **kwargs):
    """
    Log, at INFO, that a tool call ended, whether it succeeded, and how long it took.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param success: Whether the request succeeded.
    :param duration: Seconds that the request took.
    """
    logger.info(
        "%s success: %s duration: %.3fs",
        plugin.name,
        success,
        duration,
    )
