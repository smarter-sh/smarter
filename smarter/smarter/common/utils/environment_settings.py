"""
Log the platform's configuration on startup, without revealing secrets.

Most problems with a new deployment are caused by its configuration. The log therefore states the effective values of
the settings and the environment variables that they come from. Secrets are masked except for their last characters,
which allow an operator to verify which key is in use. Email addresses and names of contacts are masked as well, because
the web console displays the log to users.

There are two views of the configuration, both of which are limited to a group, i.e. a common prefix such as
``PLATFORM`` or ``APP_LLMCLIENT``:

- :func:`log_environment_settings` logs all settings of a group, including those that have their default value. The
  settings module of each environment calls it for ``PLATFORM``.
- :func:`log_environment_variables` logs only the environment variables that are set. Each Django app calls it for its
  own variables when it is ready.
"""

import os
from collections.abc import Mapping
from typing import Any, Optional, Protocol

from pydantic import BaseModel, SecretStr

from .utils import ENVIRONMENT_VARIABLE_PREFIX, mask_email, mask_identifier

ENVIRONMENT_VARIABLE_LOG_INDENT = " " * 2
"""The indentation of the lines that :func:`log_environment_variables` logs."""

SECRET_VISIBLE_CHARACTERS = 4
"""The number of characters at the end of a secret that are logged, e.g. ``****IAUA``."""


class SmarterDebugLogger(Protocol):  # pylint: disable=too-few-public-methods
    """
    An object with the ``debug()`` method of a logger.

    The type covers both :class:`logging.Logger` and Smarter's ``WaffleSwitchedLoggerWrapper``, which isn't a subclass
    of it.
    """

    def debug(self, msg: Any, *args: Any, **kwargs: Any) -> Any:
        """
        Log a message at DEBUG level.

        :param msg: The message, with %-style placeholders for ``args``.
        :returns: The result of the logger's method, which is ignored.
        """


def environment_setting_log_value(field_name: str, value: object) -> str:
    """
    Convert the value of a setting to a text that can be logged safely.

    - A ``SecretStr`` is masked, except for its last :data:`SECRET_VISIBLE_CHARACTERS` characters. If it is empty or a
      placeholder, the text is ``not set``.
    - An email address, or the name of a contact, is masked. These are recognized by the name of the field.
    - A list is shown with its items, and a regular expression with its pattern.

    :param field_name: The name of the field, e.g. ``platform_root_domain``.
    :param value: The value of the field.
    :returns: The text.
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
    Return the settings of a group, with values that can be logged safely.

    The keys are the environment variables of the settings, whether they are set or not.

    .. code-block:: python

        get_environment_settings(smarter_settings, "PLATFORM")
        # {"SMARTER_PLATFORM_ADMIN_PASSWORD": "****c0de", ..., "SMARTER_PLATFORM_ROOT_DOMAIN": "example.com", ...}

    :param settings: The settings, i.e. ``smarter_settings``.
    :param group: The common prefix of the settings, e.g. ``PLATFORM``, ``SUBSYSTEM`` or ``APP``.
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
    Log the settings of a group at DEBUG level.

    Each setting is on a line of its own, and a row of asterisks separates the group from other messages. The messages
    are attributed to the caller, not to this module.

    :param logger: The logger of the caller.
    :param settings: The settings, i.e. ``smarter_settings``.
    :param group: The common prefix of the settings, e.g. ``PLATFORM``.
    """
    # stacklevel=2: each line names the caller, e.g. smarter.settings.prod, not this function.
    logger.debug("*" * 80, stacklevel=2)
    for variable, value in get_environment_settings(settings, group).items():
        logger.debug("%s: %s", variable, value, stacklevel=2)
    logger.debug("*" * 80, stacklevel=2)


SECRET_NAME_SUFFIXES = ("_KEY", "_SECRET", "_PASSWORD", "_TOKEN", "_B64")
"""The endings that identify an environment variable as a secret, e.g. ``_KEY`` in ``OPENAI_API_KEY``."""


def looks_like_a_secret(variable: str) -> bool:
    """
    Return whether an environment variable probably contains a secret, judging by its name.

    It is needed for variables that don't correspond to a setting, whose type would otherwise identify them as a secret.

    :param variable: The name, e.g. ``OPENAI_API_KEY``.
    :returns: True if the name ends with one of the :data:`SECRET_NAME_SUFFIXES`, regardless of case.
    """
    name = variable.upper()
    retval = name.endswith(SECRET_NAME_SUFFIXES)
    return retval


def get_environment_variables(
    settings: BaseModel, group: str, environ: Optional[Mapping[str, str]] = None
) -> dict[str, str]:
    """
    Return the environment variables of a group, with values that can be logged safely.

    If a variable corresponds to a setting, the value is that of the setting, i.e. the one that the platform uses after
    validation. Otherwise, it is the value of the variable, which is masked if :func:`looks_like_a_secret` recognizes it
    as a secret.

    .. code-block:: python

        get_environment_variables(smarter_settings, "APP_LLMCLIENT")
        # {"SMARTER_APP_LLMCLIENT_ENABLE": "True", "SMARTER_APP_LLMCLIENT_TASKS_DEFAULT_TTL": "600"}

    :param settings: The settings, i.e. ``smarter_settings``.
    :param group: The common prefix of the variables, e.g. ``APP_LLMCLIENT``. Variables with and without ``SMARTER_`` in
        front of it are included.
    :param environ: The environment. The default is that of the process.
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
    Log the environment variables of a group at DEBUG level.

    An app calls it immediately after it logs that it is ready. The lines are indented, to show that they belong to that
    message. :func:`get_environment_variables` determines the values.

    :param logger: The logger of the caller, to which the messages are attributed.
    :param settings: The settings, i.e. ``smarter_settings``.
    :param group: The common prefix of the variables, e.g. ``APP_LLMCLIENT``.
    """
    for variable, value in get_environment_variables(settings, group).items():
        logger.debug("%s - %s: %s", ENVIRONMENT_VARIABLE_LOG_INDENT, variable, value, stacklevel=2)
