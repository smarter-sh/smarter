"""
Helpers of the settings modules, which are not settings themselves.

The settings diagnostics that every environment's module logs, after its overrides.
"""

import os
import sys
import time
from collections.abc import Mapping

from smarter.__version__ import __version__ as smarter_version
from smarter.common.conf import smarter_settings
from smarter.common.helpers.resources import log_resource_limits
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


def default_storage_backend(settings: Mapping[str, object]) -> str:
    """
    Return the backend of the default storage in ``STORAGES``.

    :param settings: A settings module's namespace.
    :returns: Its dotted path, or ``unknown`` when ``STORAGES`` has no default.
    """
    storages = settings.get("STORAGES")
    if not isinstance(storages, dict):
        return "unknown"
    default_storage = storages.get("default")
    if not isinstance(default_storage, dict):
        return "unknown"
    backend = str(default_storage.get("BACKEND", "unknown"))
    return backend


def log_smtp_configuration(settings: Mapping[str, object]) -> None:
    """
    Log the SMTP server that email is sent through, or warn that there is none.

    The kinds of pod that send no email, e.g. Celery Beat and the restricted workers, are given no
    SMTP settings, by design (ADR-038, ``smarter_settings.sends_email``), so they don't warn: they
    confirm, at INFO, that email is disabled there (issues #1069 and #1117). Called by
    :func:`log_settings_diagnostics`, its log entries are named after the environment's module, as
    that function's are. With ``smarter_settings.subsystem_email_backend`` ``ses`` there is no SMTP
    server: it logs the SES region instead, or warns that SES lacks a From address or a region (#1085).

    :param settings: The environment's settings module's namespace.
    """
    if smarter_settings.subsystem_email_backend == "ses":
        if smarter_settings.email_is_configured:
            logger.debug("Email is sent with AWS SES, in %s", smarter_settings.aws_region, stacklevel=3)
            return
        if smarter_settings.sends_email:
            logger.warning("AWS SES email needs a From address and an AWS region", stacklevel=3)
        return
    if smarter_settings.smtp_is_configured:
        logger.debug(
            "SMTP server configured: %s:%s (SSL=%s, TLS=%s)",
            settings["SMTP_HOST"],
            settings["SMTP_PORT"],
            settings["SMTP_USE_SSL"],
            settings["SMTP_USE_TLS"],
            stacklevel=3,
        )
        return
    if not smarter_settings.sends_email:
        pod_description = smarter_settings.pod_description()
        logger.info("SMTP is disabled %s, by design: it sends no email.", pod_description, stacklevel=3)
        return
    logger.warning("SMTP server not configured", stacklevel=3)


def log_container_diagnostics() -> None:
    """
    Log the container's uptime, its CPU and memory limits, and its Debian version.

    Linux keeps them in files, such as ``/proc/uptime``, that other operating systems don't have. When the settings are
    loaded directly on a developer's Mac, for example to build the documentation, one DEBUG entry says that they are
    skipped. On Linux the files are expected, so a missing one is a warning, in the local Docker stack too: this is why
    the check is of the operating system, and not of ``smarter_settings.environment_is_local``.

    Called by :func:`log_settings_diagnostics`, its log entries are named after the environment's module, as that
    function's are.
    """
    if sys.platform != "linux":
        logger.debug(
            "Running on %s, not Linux. Skipping the container uptime, resource limits and Debian version.",
            sys.platform,
            stacklevel=3,
        )
        return

    try:
        with open("/proc/uptime", encoding="utf-8") as f:
            uptime_seconds = float(f.readline().split()[0])
            uptime_str = time.strftime("%H:%M:%S", time.gmtime(uptime_seconds))
            logger.debug("Container uptime: %s", uptime_str, stacklevel=3)
    except FileNotFoundError:
        logger.warning("Container uptime not available", stacklevel=3)
    except OSError as e:
        logger.error("Error reading container uptime: %s", e, stacklevel=3)

    log_resource_limits(logger)

    try:
        with open("/etc/debian_version", encoding="utf-8") as f:
            debian_version = f.read().strip()
        logger.debug("Debian v%s %s", debian_version, os.uname().version, stacklevel=3)
    except FileNotFoundError:
        logger.warning("Debian version file not found", stacklevel=3)
    except OSError as e:
        logger.error("Error reading Debian version: %s", e, stacklevel=3)


def log_settings_diagnostics(settings: Mapping[str, object]) -> None:
    """
    Log the platform's diagnostics, and the settings that every environment shares, outside of manage.py.

    Each environment's module calls it with its ``globals()``, after
    :func:`smarter.settings.utils.overrides.apply_overrides`, so that the log shows the values that Django
    runs with, the deployment's overrides included, rather than this module's. The log entries are named
    after the caller, the environment's module, e.g. ``smarter.settings.prod``.

    :param settings: The environment's settings module's namespace.
    """
    if not (smarter_settings.platform_settings_output or "manage.py" not in sys.argv[0]):
        return
    logger.debug("=" * 80, stacklevel=2)
    logger.debug("%s Settings diagnostics information %s", "=" * (40 - 17), "=" * (40 - 18), stacklevel=2)
    logger.debug("=" * 80, stacklevel=2)
    logger.debug("Django settings module: %s", os.environ.get("DJANGO_SETTINGS_MODULE"), stacklevel=2)

    log_container_diagnostics()

    logger.debug("Python v%s", sys.version, stacklevel=2)
    from django import get_version

    logger.debug("Django v%s", get_version(), stacklevel=2)
    logger.debug("Smarter v%s", smarter_version, stacklevel=2)
    logger.debug("Storages backend: %s", default_storage_backend(settings), stacklevel=2)
    log_smtp_configuration(settings)
    # the settings have already warned, once, if AWS is not configured.
    logger.debug("AWS is configured: %s", smarter_settings.aws_is_configured, stacklevel=2)
    logger.debug("=" * 80, stacklevel=2)
