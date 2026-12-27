"""
Logging of the platform's settings and environment variables, with secrets and personal data masked.

The settings are grouped by prefix. For example, the ``platform_*`` fields of ``smarter_settings`` correspond to the
``SMARTER_PLATFORM_*`` environment variables, and the ``app_*`` fields to ``SMARTER_APP_*``. See
:data:`smarter.common.utils.utils.ENVIRONMENT_VARIABLE_PREFIX`.
"""

import os
from collections.abc import Mapping
from typing import Any, Optional, Protocol

from pydantic import BaseModel, SecretStr

from .utils import ENVIRONMENT_VARIABLE_PREFIX, mask_email, mask_identifier

ENVIRONMENT_VARIABLE_LOG_INDENT = " " * 2
"""The indentation of the variables that :func:`log_environment_variables` logs."""

SECRET_VISIBLE_CHARACTERS = 4
"""The number of characters at the end of a secret that the log shows, e.g. ``****IAUA``."""


class SmarterDebugLogger(Protocol):  # pylint: disable=too-few-public-methods
    """Any object that has a logger's ``debug()`` method, e.g. a ``WaffleSwitchedLoggerWrapper``."""

    def debug(self, msg: Any, *args: Any, **kwargs: Any) -> Any:
        """Log a message at DEBUG."""


def environment_setting_log_value(field_name: str, value: object) -> str:
    """
    Return the value of a setting in a form that is safe to log.

    Only the last :data:`SECRET_VISIBLE_CHARACTERS` characters of a ``SecretStr`` are included, so that an operator can
    identify the key in use. Email addresses and the names of contacts are masked. Regular expressions are shown as
    their patterns.

    :param field_name: The name of the field, e.g. ``platform_root_domain``.
    :param value: The value of the field.
    :returns: The text to log, which is ``not set`` for a missing secret.
    """
    # imported here: smarter.common.conf imports this package.
    from smarter.common.conf.env import (  # pylint: disable=import-outside-toplevel
        is_missing_value,
    )

    if isinstance(value, SecretStr):
        if is_missing_value(value):
            return "not set"
        masked = mask_identifier(value.get_secret_value(), visible=SECRET_VISIBLE_CHARACTERS)
        return masked
    if value is None:
        return "None"
    if "email" in field_name:
        return mask_email(str(value))
    if field_name.endswith("primary_contact"):
        return mask_identifier(str(value), visible=2)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(getattr(item, "pattern", str(item)) for item in value) + "]"
    return str(value)


def get_environment_settings(settings: BaseModel, group: str) -> dict[str, str]:
    """
    Return the settings of a group, keyed by environment variable, with values that are safe to log.

    .. code-block:: python

        get_environment_settings(smarter_settings, "PLATFORM")["SMARTER_PLATFORM_ROOT_DOMAIN"]  # "example.com"

    :param settings: The settings, e.g. ``smarter_settings``.
    :param group: The group, e.g. ``PLATFORM``, ``SUBSYSTEM`` or ``APP``.
    :returns: The values from :func:`environment_setting_log_value`, sorted by variable.
    """
    prefix = f"{ENVIRONMENT_VARIABLE_PREFIX}{group.upper()}"
    field_prefix = f"{group.lower()}_"
    retval: dict[str, str] = {}
    for field_name in sorted(type(settings).model_fields):
        if not field_name.startswith(field_prefix):
            continue
        variable = f"{prefix}_{field_name.removeprefix(field_prefix).upper()}"
        retval[variable] = environment_setting_log_value(field_name, getattr(settings, field_name))
    return retval


def log_environment_settings(logger: SmarterDebugLogger, settings: BaseModel, group: str) -> None:
    """
    Log the settings of a group at DEBUG, one per line, between horizontal rules.

    :param logger: The logger of the caller.
    :param settings: The settings, e.g. ``smarter_settings``.
    :param group: The group, e.g. ``PLATFORM``.
    """
    # stacklevel=2: each line names the caller, e.g. smarter.settings.prod, not this function.
    logger.debug("*" * 80, stacklevel=2)
    for variable, value in get_environment_settings(settings, group).items():
        logger.debug("%s: %s", variable, value, stacklevel=2)
    logger.debug("*" * 80, stacklevel=2)


SECRET_NAME_SUFFIXES = ("_KEY", "_SECRET", "_PASSWORD", "_TOKEN", "_B64")
"""The suffixes of the names of environment variables that contain secrets, e.g. ``..._API_KEY``."""


def looks_like_a_secret(variable: str) -> bool:
    """
    Return whether the name of an environment variable indicates that it contains a secret.

    :param variable: The name, e.g. ``SMARTER_APP_PROVIDER_OPENAI_API_KEY``.
    :returns: True if the name ends with one of the :data:`SECRET_NAME_SUFFIXES`.
    """
    name = variable.upper()
    retval = name.endswith(SECRET_NAME_SUFFIXES)
    return retval


def get_environment_variables(
    settings: BaseModel, group: str, environ: Optional[Mapping[str, str]] = None
) -> dict[str, str]:
    """
    Return the environment variables of a group, with values that are safe to log.

    The names begin with ``SMARTER_<group>_`` or ``<group>_``, both of which :func:`smarter.common.conf.env.get_env`
    reads. If a variable corresponds to a field of ``settings``, the value is that of the field. Otherwise, the value is
    that of the variable, and is masked if :func:`looks_like_a_secret` returns True for its name.

    .. code-block:: python

        get_environment_variables(smarter_settings, "APP_LLMCLIENT")
        # {"SMARTER_APP_LLMCLIENT_ENABLE": "True", "SMARTER_APP_LLMCLIENT_TASKS_DEFAULT_TTL": "600"}

    :param settings: The settings, e.g. ``smarter_settings``.
    :param group: The group, e.g. ``APP_LLMCLIENT``, in upper or lower case.
    :param environ: The environment, which defaults to ``os.environ``.
    :returns: The values of the variables that are set, sorted by name.
    """
    if environ is None:
        environ = os.environ
    group_prefix = f"{group.upper()}_"
    fields = type(settings).model_fields
    retval: dict[str, str] = {}
    for variable in sorted(environ):
        name = variable.removeprefix(ENVIRONMENT_VARIABLE_PREFIX)
        if not name.startswith(group_prefix):
            continue
        field_name = name.lower()
        if field_name in fields:
            retval[variable] = environment_setting_log_value(field_name, getattr(settings, field_name))
        elif looks_like_a_secret(variable):
            retval[variable] = environment_setting_log_value(field_name, SecretStr(environ[variable]))
        else:
            retval[variable] = environ[variable]
    return retval


def log_environment_variables(logger: SmarterDebugLogger, settings: BaseModel, group: str) -> None:
    """
    Log the environment variables of a group at DEBUG, one per line.

    The lines are indented, because they follow a message of the caller, e.g. ``LLMClient app is READY``. See
    :func:`get_environment_variables`.

    :param logger: The logger of the caller.
    :param settings: The settings, e.g. ``smarter_settings``.
    :param group: The group, e.g. ``APP_LLMCLIENT``.
    """
    for variable, value in get_environment_variables(settings, group).items():
        logger.debug("%s - %s: %s", ENVIRONMENT_VARIABLE_LOG_INDENT, variable, value, stacklevel=2)
