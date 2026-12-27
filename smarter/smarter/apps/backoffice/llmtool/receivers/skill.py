# pylint: disable=W0613
"""
Logs SkillPlugin tool calls, and the retrieval of remote skills.

The arguments of a call are logged by name and length, and its response by its length, because both can hold personal
data. The signals are in :mod:`smarter.apps.backoffice.llmtool.signals.skill`.
"""

from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..signals.skill import (
    skill_plugin_failed,
    skill_plugin_request_completed,
    skill_plugin_request_started,
    skill_plugin_responded,
    skill_plugin_retrieval_failed,
    skill_plugin_retrieval_started,
    skill_plugin_retrieved,
)
from .utils import argument_lengths, response_characters

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING])


@receiver(skill_plugin_request_started, dispatch_uid="skill_plugin_request_started")
def handle_skill_plugin_request_started(sender, plugin: PluginBase, function_args=None, **kwargs):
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


@receiver(skill_plugin_responded, dispatch_uid="skill_plugin_responded")
def handle_skill_plugin_responded(sender, plugin: PluginBase, response=None, cached: bool = False, **kwargs):
    """
    Log, at INFO, that a tool call returned a response, with its length, and whether it came from the cache.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param response: The response, whose length in characters is logged.
    :param cached: Whether the response was served from the cache.
    :param kwargs: The signal's other arguments, of which ``resource`` are logged.
    """
    logger.info(
        "%s resource: %s characters: %s cached: %s",
        plugin.name,
        kwargs.get("resource"),
        response_characters(response),
        cached,
    )


@receiver(skill_plugin_failed, dispatch_uid="skill_plugin_failed")
def handle_skill_plugin_failed(sender, plugin: PluginBase, error: str, **kwargs):
    """
    Log, at WARNING, that a tool call failed, and why.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param error: Why it failed.
    """
    logger.warning("%s failed: %s", plugin.name, error)


@receiver(skill_plugin_request_completed, dispatch_uid="skill_plugin_request_completed")
def handle_skill_plugin_request_completed(sender, plugin: PluginBase, success: bool, duration: float, **kwargs):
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


@receiver(skill_plugin_retrieval_started, dispatch_uid="skill_plugin_retrieval_started")
def handle_skill_plugin_retrieval_started(sender, plugin: PluginBase, url: str, **kwargs):
    """
    Log, at INFO, that a plugin began to retrieve its skill.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param url: The URL.
    """
    logger.info("%s url: %s", plugin.name, url)


@receiver(skill_plugin_retrieved, dispatch_uid="skill_plugin_retrieved")
def handle_skill_plugin_retrieved(sender, plugin: PluginBase, url: str, **kwargs):
    """
    Log, at INFO, that a plugin retrieved its skill, with its name, its number of files, and how long it took.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param url: The URL.
    :param kwargs: The signal's other arguments, of which ``skill_name``, ``resource_count``, ``duration`` are logged.
    """
    logger.info(
        "%s url: %s skill_name: %s resource_count: %s duration: %.3fs",
        plugin.name,
        url,
        kwargs.get("skill_name"),
        kwargs.get("resource_count"),
        kwargs.get("duration", 0.0),
    )


@receiver(skill_plugin_retrieval_failed, dispatch_uid="skill_plugin_retrieval_failed")
def handle_skill_plugin_retrieval_failed(sender, plugin: PluginBase, url: str, error: str, **kwargs):
    """
    Log, at WARNING, that a plugin could not retrieve its skill, and why.

    :param sender: The class that sent the signal.
    :param plugin: The plugin.
    :param url: The URL.
    :param error: Why it failed.
    """
    logger.warning(
        "%s url: %s failed: %s",
        plugin.name,
        url,
        error,
    )
