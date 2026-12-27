"""Functions that read, convert and inspect environment variables."""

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

EnvValueType = Union[str, bool, int, float, list[str], SmarterDictType, None]
"""The types of value that :func:`get_env` can return."""


def is_missing_value(value: Any) -> bool:
    """
    Return whether a configuration value is missing.

    A value is missing if it is None, empty, or a placeholder that begins with ``SET-ME``, such as those in
    ``.env.example`` and the ``values.yaml`` file of the Helm chart.

    :param value: The value, which can be a :class:`pydantic.SecretStr`.
    :returns: True if the value is missing.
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

    Docker Compose and python-dotenv remove the quotes in ``.env``, e.g. in ``NAME="value"``, but ``make`` exports them
    as part of the value.

    :param value: The value of an environment variable.
    :returns: The value without whitespace and quotes.
    """
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def read_environment_variable(var_name: str) -> Optional[str]:
    """
    Return the value of an environment variable, whose name can have the ``SMARTER_`` prefix.

    The name without the prefix takes precedence.

    :param var_name: The name without the prefix, e.g. ``DEBUG_MODE``.
    :returns: The value without surrounding whitespace and quotes, or None if the variable isn't set.
    """
    value = os.environ.get(var_name)
    if not value:
        value = os.environ.get(f"{ENVIRONMENT_VARIABLE_PREFIX}{var_name}")
    if value is None:
        return None
    return unquoted(value)


def _cast_number(var_name: str, val: str, default: Union[int, float]) -> Union[int, float]:
    """Convert a value to an integer or a float, or return the default and log a warning if it is invalid."""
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
    """Parse a JSON object, or return the default and log a warning if the value is invalid."""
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
    Convert the value of an environment variable to the type of its default.

    These types are supported:

    - str: surrounding whitespace is removed.
    - bool: ``true``, ``1``, ``t``, ``y`` and ``yes`` are True, in upper or lower case. Any other value is False.
    - int and float.
    - list: the value is split at commas.
    - dict: the value is parsed as JSON.

    If the value can't be converted, a warning that doesn't include the value is logged, and the default is returned.

    :param var_name: The name of the variable, for log messages.
    :param val: The value, or None if the variable isn't set.
    :param default: The default, which determines the type.
    :return: The converted value, or the default if the value is missing or invalid.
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
    Return the value of an environment variable, converted to the type of its default.

    See :func:`read_environment_variable` for the lookup, and :func:`cast_environment_value` for the conversion.

    :param var_name: The name of the variable, without the ``SMARTER_`` prefix.
    :param default: The value if the variable isn't set or is invalid. It also determines the type of the result.
    :param is_secret: Whether to mask the value in log messages.
    :param is_required: Whether to log a warning if the variable isn't set.
    :return: The converted value, or the default.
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
    Return the environment variables that a setting is read from.

    :param name: The name of the setting, e.g. ``subsystem_smtp_password``.
    :param field: The field of the setting.
    :returns: The names in the field's ``validation_alias``, or else ``SMARTER_<NAME>``.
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
    Return whether any of the given variables has a value in the environment.

    :param environ: The environment of the process.
    :param variables: The names of the variables.
    :returns: True if one of them has a value that isn't missing. See :func:`is_missing_value`.
    """
    for variable in variables:
        text = environ.get(variable, "")
        if text.strip() and not is_missing_value(text):
            return True
    return False


def given_variables(settings_class: type[BaseModel], environ: Mapping[str, str]) -> list[str]:
    """
    Return the environment variables that provide values for the settings.

    The result contains only names, never values, and is therefore safe to log.

    :param settings_class: The class of the settings, :class:`smarter.common.conf.settings.Settings`.
    :param environ: The environment of the process.
    :returns: The names of the variables that have a value, sorted.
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
