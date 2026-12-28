# pylint: disable=W0613
"""
Logs the installation of Smarter Extensions, and the calls of their tools.

The arguments of a call are logged by name and length, and its response by its length, because both can hold personal
data. The signals are in :mod:`smarter.apps.backoffice.llmtool.signals.extension`.
"""

import threading

from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..signals.extension import (
    extension_disabled,
    extension_enabled,
    extension_installed,
    extension_tool_called,
    extension_tool_completed,
    extension_tool_failed,
    extension_tool_responded,
    extension_uninstalled,
    extension_upgraded,
)
from .utils import argument_lengths

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.EXTENSION_LOGGING]
)


@receiver(extension_installed, dispatch_uid="extension_installed")
def handle_extension_installed(sender, extension, version, **kwargs):
    """
    Log, at INFO, that an extension was installed, and its version.

    :param sender: The class that sent the signal.
    :param extension: The extension.
    :param version: The installed ExtensionVersion.
    """
    logger.info("%s version: %s", extension.slug, version.version)


@receiver(extension_upgraded, dispatch_uid="extension_upgraded")
def handle_extension_upgraded(sender, extension, version, previous_version: str, **kwargs):
    """
    Log, at INFO, that an extension's version changed, by an update or a rollback.

    :param sender: The class that sent the signal.
    :param extension: The extension.
    :param version: The ExtensionVersion that is now installed.
    :param previous_version: The version that was installed before.
    """
    logger.info(
        "%s version: %s previous_version: %s",
        extension.slug,
        version.version,
        previous_version,
    )


@receiver(extension_uninstalled, dispatch_uid="extension_uninstalled")
def handle_extension_uninstalled(sender, slug: str, **kwargs):
    """
    Log, at INFO, that an extension was uninstalled.

    :param sender: The class that sent the signal.
    :param slug: The extension's slug.
    """
    logger.info("%s", slug)


@receiver(extension_enabled, dispatch_uid="extension_enabled")
def handle_extension_enabled(sender, extension, **kwargs):
    """
    Log, at INFO, that an extension was enabled.

    :param sender: The class that sent the signal.
    :param extension: The extension.
    """
    logger.info("%s", extension.slug)


@receiver(extension_disabled, dispatch_uid="extension_disabled")
def handle_extension_disabled(sender, extension, reason: str = "", **kwargs):
    """
    Log, at WARNING, that an extension was disabled, and why.

    :param sender: The class that sent the signal.
    :param extension: The extension.
    :param reason: Why it was disabled.
    """
    logger.warning("%s reason: %s", extension.slug, reason)


@receiver(extension_tool_called, dispatch_uid="extension_tool_called")
def handle_extension_tool_called(sender, slug: str, version: str, tool_name: str, arguments=None, **kwargs):
    """
    Log, at INFO, that an LLM called an extension's tool, with its arguments' names and lengths.

    :param sender: The class that sent the signal.
    :param slug: The extension's slug.
    :param version: The extension's version.
    :param tool_name: The tool's name.
    :param arguments: The arguments that the LLM called the tool with, whose names and lengths are logged.
    """
    logger.info(
        "%s %s %s arguments: %s",
        slug,
        version,
        tool_name,
        argument_lengths(arguments),
    )


@receiver(extension_tool_responded, dispatch_uid="extension_tool_responded")
def handle_extension_tool_responded(
    sender, slug: str, version: str, tool_name: str, characters: int = 0, cached: bool = False, **kwargs
):
    """
    Log, at INFO, that an extension's tool returned a result, with its length, and whether it came from the cache.

    :param sender: The class that sent the signal.
    :param slug: The extension's slug.
    :param version: The extension's version.
    :param tool_name: The tool's name.
    :param characters: The length of the tool's result, in characters.
    :param cached: Whether the response was served from the cache.
    """
    logger.info(
        "%s %s %s characters: %s cached: %s",
        slug,
        version,
        tool_name,
        characters,
        cached,
    )


@receiver(extension_tool_failed, dispatch_uid="extension_tool_failed")
def handle_extension_tool_failed(sender, slug: str, version: str, tool_name: str, error: str, **kwargs):
    """
    Log, at WARNING, that an extension's tool failed, and why.

    The name of the thread that ran the tool is logged too: the signal is sent from that thread, so its receivers run in
    it too.

    :param sender: The class that sent the signal.
    :param slug: The extension's slug.
    :param version: The extension's version.
    :param tool_name: The tool's name.
    :param error: Why it failed.
    """
    logger.warning(
        "%s %s %s failed in thread %s: %s",
        slug,
        version,
        tool_name,
        threading.current_thread().name,
        error,
    )


@receiver(extension_tool_completed, dispatch_uid="extension_tool_completed")
def handle_extension_tool_completed(
    sender, slug: str, version: str, tool_name: str, success: bool, duration: float, **kwargs
):
    """
    Log, at INFO, that a call of an extension's tool ended, whether it succeeded, and how long it took.

    :param sender: The class that sent the signal.
    :param slug: The extension's slug.
    :param version: The extension's version.
    :param tool_name: The tool's name.
    :param success: Whether the request succeeded.
    :param duration: Seconds that the request took.
    """
    logger.info(
        "%s %s %s success: %s duration: %.3fs",
        slug,
        version,
        tool_name,
        success,
        duration,
    )
