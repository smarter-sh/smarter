"""
Read environment variables, and convert them to Python types.

An environment variable is always text. The functions in this module handle the differences between that text and the
value that the code needs:

- :func:`get_env` returns a variable as the type of its default, e.g. ``"600"`` as 600.
- :func:`is_missing_value` recognizes values that the operator hasn't set, including placeholders such as
  ``SET-ME-PLEASE``.
- :func:`unquoted` removes quotes that some tools preserve and others don't.
- :func:`given_variables` lists the variables that configure a process, for the startup message in the log.

New configuration belongs in :mod:`smarter.common.conf.settings`, whose fields are validated and documented.
:func:`get_env` is for values that are needed before the settings exist.
"""

import os
from collections.abc import Mapping
from typing import Any, Optional, Union, overload

from pydantic import AliasChoices, BaseModel, SecretStr
from pydantic.fields import FieldInfo

from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.utils.utils import (
    ENVIRONMENT_VARIABLE_PREFIX,
    bool_environment_variable,
)
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .const import DEFAULT_MISSING_VALUE

logger = logging.getSmarterLogger(__name__)
VERBOSE_CONSOLE_OUTPUT = bool_environment_variable("SMARTER_PLATFORM_SETTINGS_OUTPUT", False)
"""
Whether :func:`get_env` prints each variable that it reads, with secrets masked.

Set the environment variable ``SMARTER_PLATFORM_SETTINGS_OUTPUT`` to true to find out why a setting doesn't have the
expected value.
"""

EnvValueType = Union[str, bool, int, float, list[str], SmarterDictType, None]
"""The types of value that :func:`get_env` can return."""


def is_missing_value(value: Any) -> bool:
    """
    Return whether the operator hasn't provided a configuration value.

    .. code-block:: python

        is_missing_value("SET-ME-PLEASE")  # True
        is_missing_value("  ")             # True
        is_missing_value("example.com")    # False

    Any text that begins with ``SET-ME`` is a placeholder, such as those in ``.env.example`` and in the ``values.yaml``
    file of the Helm chart. Without this check, a placeholder would be sent to a service as if it were a password.

    :param value: The value, which can be a :class:`pydantic.SecretStr`.
    :returns: True if the value is None, empty or a placeholder.
    """
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    if value is None:
        return True
    text = str(value).strip()
    return not text or text.upper().startswith("SET-ME")


def unquoted(value: str) -> str:
    """
    Remove surrounding whitespace and one pair of matching quotes from a value.

    The line ``NAME="value"`` in ``.env`` is interpreted differently by different tools. Docker Compose and
    python-dotenv remove the quotes, but ``make`` exports them as part of the value. With this function, the platform
    behaves the same in both cases.

    .. code-block:: python

        unquoted('"example.com"')  # "example.com"
        unquoted('"example.com')   # '"example.com'

    :param value: The value of an environment variable.
    :returns: The value without surrounding whitespace and quotes.
    """
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def read_environment_variable(var_name: str) -> Optional[str]:
    """
    Return the text of an environment variable, whose name can have the prefix ``SMARTER_``.

    If both ``DEBUG_MODE`` and ``SMARTER_DEBUG_MODE`` are set, the one without the prefix takes precedence.

    :param var_name: The name without the prefix, e.g. ``DEBUG_MODE``.
    :returns: The value without surrounding whitespace and quotes, or None if neither variable is set.
    """
    value = os.environ.get(var_name)
    if not value:
        value = os.environ.get(f"{ENVIRONMENT_VARIABLE_PREFIX}{var_name}")
    if value is None:
        return None
    return unquoted(value)


def _cast_number(var_name: str, val: str, default: Union[int, float]) -> Union[int, float]:
    """
    Convert the text of an environment variable to a number, on behalf of :func:`cast_environment_value`.

    :param var_name: The name of the variable, for the log message.
    :param val: The text.
    :param default: The default, whose type, int or float, is that of the result.
    :returns: The number. If the text isn't one, a warning is logged and the default is returned.
    """
    number_type = type(default)
    try:
        return number_type(val)
    except (ValueError, TypeError):
        logger.warning(
            "Environment variable %s cannot be converted to %s. Using its default.",
            var_name,
            number_type.__name__,
        )
        return default


def _cast_dict(var_name: str, val: str, default: SmarterDictType) -> SmarterDictType:
    """
    Parse the text of an environment variable as a JSON object, on behalf of :func:`cast_environment_value`.

    :param var_name: The name of the variable, for the log message.
    :param val: The text.
    :param default: The default.
    :returns: The dictionary. If the text isn't a JSON object, a warning is logged and the default is returned.
    """
    try:
        parsed = json.loads(val)
    except json.JSONDecodeError:
        logger.warning("Environment variable %s is not valid JSON. Using its default.", var_name)
        return default
    if not isinstance(parsed, dict):
        logger.warning("Environment variable %s cannot be converted to dict. Using its default.", var_name)
        return default
    return parsed


def cast_environment_value(var_name: str, val: Optional[str], default: EnvValueType) -> EnvValueType:
    """
    Convert the text of an environment variable to the type of its default.

    .. code-block:: python

        cast_environment_value("TIMEOUT", "600", 30)       # 600
        cast_environment_value("DEBUG", "yes", False)      # True
        cast_environment_value("HOSTS", "a.com, b.com", [])  # ["a.com", "b.com"]

    The type of the default determines the conversion:

    - str: Surrounding whitespace is removed.
    - bool: ``true``, ``1``, ``t``, ``y`` and ``yes`` are True, regardless of case. Any other value is False.
    - int and float: The text is parsed as a number.
    - list: The text is split at commas.
    - dict: The text is parsed as a JSON object.

    An invalid value doesn't raise an exception. A warning is logged, which contains the name of the variable but not
    its value, and the default is returned.

    :param var_name: The name of the variable, for log messages.
    :param val: The text, or None if the variable isn't set.
    :param default: The default, which also determines the type of the result.
    :returns: The converted value, or the default if the value is missing, a placeholder or invalid.
    """
    if val is None:
        return default
    if val == DEFAULT_MISSING_VALUE:
        return default
    if isinstance(default, str):
        return val.strip()
    # bool before int: a bool is an int.
    if isinstance(default, bool):
        return val.lower() in ["true", "1", "t", "y", "yes"]
    if isinstance(default, (int, float)):
        return _cast_number(var_name, val, default)
    if isinstance(default, list):
        items = []
        for item in val.split(","):
            stripped = item.strip()
            if stripped:
                items.append(stripped)
        return items
    if isinstance(default, dict):
        return _cast_dict(var_name, val, default)
    return val


@overload
def get_env(var_name: str, default: bool, is_secret: bool = False, is_required: bool = False) -> bool: ...


@overload
def get_env(var_name: str, default: int, is_secret: bool = False, is_required: bool = False) -> int: ...


@overload
def get_env(var_name: str, default: float, is_secret: bool = False, is_required: bool = False) -> float: ...


@overload
def get_env(var_name: str, default: list[str], is_secret: bool = False, is_required: bool = False) -> list[str]: ...


@overload
def get_env(
    var_name: str, default: SmarterDictType, is_secret: bool = False, is_required: bool = False
) -> SmarterDictType: ...


@overload
def get_env(var_name: str, default: None, is_secret: bool = False, is_required: bool = False) -> Optional[str]: ...


@overload
def get_env(
    var_name: str, default: str = DEFAULT_MISSING_VALUE, is_secret: bool = False, is_required: bool = False
) -> str: ...


def get_env(
    var_name: str, default: EnvValueType = DEFAULT_MISSING_VALUE, is_secret: bool = False, is_required: bool = False
) -> EnvValueType:
    """
    Return an environment variable, converted to the type of its default.

    .. code-block:: python

        get_env("CACHE_TIMEOUT", 600)  # an int, from CACHE_TIMEOUT or SMARTER_CACHE_TIMEOUT

    Use this function only for a value that is needed before the settings are created. Otherwise, declare a field in
    :mod:`smarter.common.conf.settings`.

    :param var_name: The name of the variable, without the prefix ``SMARTER_``. See :func:`read_environment_variable`.
    :param default: The result if the variable isn't set or is invalid. It also determines the type of the result, as
        described in :func:`cast_environment_value`.
    :param is_secret: Whether to mask the value in the output that :data:`VERBOSE_CONSOLE_OUTPUT` enables.
    :param is_required: Whether to log a warning if the variable isn't set.
    :returns: The converted value, or the default.
    """
    retval = read_environment_variable(var_name)
    if retval is None and is_required:
        logger.warning("Required environment variable %s is missing.", var_name)
        print(f"{SmarterFormattedText.text(__name__)} [WARNING] Required environment variable {var_name} is missing.")
        return default
    else:
        cast_val = cast_environment_value(var_name, retval, default)
        log_value = cast_val if not is_secret else "****"
        if VERBOSE_CONSOLE_OUTPUT:
            msg = f"Environment variable {var_name} found. Overriding Smarter setting from environment variable: {var_name}={repr(log_value)}"
            logger.debug(msg)
            print(f"{SmarterFormattedText.text(__name__)} {msg}")
        return cast_val


def environment_variables(name: str, field: FieldInfo) -> list[str]:
    """
    Return the names of the environment variables that can provide the value of a setting.

    :param name: The name of the setting, e.g. ``subsystem_smtp_password``.
    :param field: The definition of the setting, from ``Settings.model_fields``.
    :returns: ``SMARTER_`` and the name of the setting in upper case, e.g. ``SMARTER_SUBSYSTEM_SMTP_PASSWORD``. A
        setting with a ``validation_alias`` is read from that variable instead, e.g. ``GITHUB_TOKEN``.
    """
    alias = field.validation_alias
    if isinstance(alias, str):
        return [alias]
    if isinstance(alias, AliasChoices):
        names = [choice for choice in alias.choices if isinstance(choice, str)]
        return names
    variable = f"{ENVIRONMENT_VARIABLE_PREFIX}{name.upper()}"
    return [variable]


def is_given(environ: Mapping[str, str], variables: list[str]) -> bool:
    """
    Return whether at least one of several environment variables has a value.

    .. code-block:: python

        is_given({"A": "SET-ME-PLEASE", "B": "x"}, ["A"])       # False
        is_given({"A": "SET-ME-PLEASE", "B": "x"}, ["A", "B"])  # True

    :param environ: The environment, usually ``os.environ``.
    :param variables: The names of the variables.
    :returns: True if one of them has a value that isn't missing, as defined by :func:`is_missing_value`.
    """
    for variable in variables:
        text = environ.get(variable, "")
        if text.strip() and not is_missing_value(text):
            return True
    return False


def given_variables(settings_class: type[BaseModel], environ: Mapping[str, str]) -> list[str]:
    """
    Return the names of the environment variables that provide values for the settings.

    The platform logs them on startup, so that an operator can see which variables a pod received. The values aren't
    included, so the result is safe to log.

    :param settings_class: The class of the settings, :class:`~smarter.common.conf.settings.Settings`.
    :param environ: The environment, usually ``os.environ``.
    :returns: The names, sorted. Variables that no setting reads, e.g. because of a spelling mistake, aren't included.
    """
    retval: list[str] = []
    for name, field in settings_class.model_fields.items():
        for variable in environment_variables(name, field):
            if is_given(environ, [variable]):
                retval.append(variable)
    retval.sort()
    return retval


__all__ = [
    "EnvValueType",
    "cast_environment_value",
    "environment_variables",
    "get_env",
    "given_variables",
    "is_given",
    "is_missing_value",
    "read_environment_variable",
]
