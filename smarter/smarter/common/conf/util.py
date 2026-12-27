"""Helpers for the validators of the settings."""

import re
from typing import Any, Optional, Pattern, Union

from pydantic import BaseModel, field_validator

from smarter.common.exceptions import SmarterConfigurationError

from .const import THE_EMPTY_SET
from .env import is_missing_value


def field_default(model: Union[type[BaseModel], BaseModel], field_name: str) -> Any:
    """
    Return the default of a field.

    Validators use this function to replace an empty value, so that a default is declared only once, on its field.

    :param model: The settings class, or a class that declares one group of settings. In a validator, this is ``cls``,
        which type checkers regard as an instance.
    :param field_name: The name of the field, e.g. ``debug_mode``.
    :returns: The default. If the field has a default factory, it is called.
    """
    if isinstance(model, BaseModel):
        model_class = type(model)
    else:
        model_class = model
    field = model_class.model_fields[field_name]
    default = field.get_default(call_default_factory=True)
    return default


def has_field(model: Union[type[BaseModel], BaseModel], field_name: str) -> bool:
    """
    Return whether a class declares a field.

    The model validator of a group may depend on a field of another group, e.g. ``environment``, which doesn't exist
    when the group's class is validated on its own.

    :param model: The settings class, or a class that declares one group of settings.
    :param field_name: The name of the field, e.g. ``environment``.
    :returns: True if the class declares the field.
    """
    if isinstance(model, BaseModel):
        model_class = type(model)
    else:
        model_class = model
    fields = model_class.model_fields
    return field_name in fields


def is_unset(data: object, field_name: str) -> bool:
    """
    Return whether a field is absent from the input data or has an empty value.

    :param data: The input of a ``mode="before"`` model validator.
    :param field_name: The name of the field.
    :returns: True if the field will receive its default.
    """
    if not isinstance(data, dict):
        return False
    value = data.get(field_name)
    if value is None:
        return True
    if isinstance(value, str) and value in THE_EMPTY_SET:
        return True
    return False


def input_value(model: Union[type[BaseModel], BaseModel], data: object, field_name: str) -> Any:
    """
    Return the input value of a field, or its default if it is unset.

    :param model: The settings class, or a class that declares one group of settings.
    :param data: The input of a ``mode="before"`` model validator.
    :param field_name: The name of the field.
    :returns: The value, before validation.
    """
    if is_unset(data, field_name):
        return field_default(model, field_name)
    assert isinstance(data, dict)
    return data[field_name]


def with_derived_default(data: object, field_name: str, value: object) -> object:
    """
    Set a field that is unset to a default that depends on other fields.

    :param data: The input of a ``mode="before"`` model validator.
    :param field_name: The name of the field.
    :param value: The derived default.
    :returns: A copy of the data that includes the default, or ``data`` itself if the field already has a value.
    """
    if not is_unset(data, field_name):
        return data
    assert isinstance(data, dict)
    derived = dict(data)
    derived[field_name] = value
    return derived


def comma_separated(v: Any) -> Any:
    """
    Split a comma-separated string, e.g. ``"a, b,"``, into a list.

    :param v: The input value of a list setting.
    :returns: The items, without whitespace and empty items. A value that isn't a string is returned unchanged.
    """
    if not isinstance(v, str):
        return v
    items = []
    for item in v.split(","):
        stripped = item.strip()
        if stripped:
            items.append(stripped)
    return items


def before_field_validator(*args, **kwargs):
    """Return Pydantic's ``field_validator`` with ``mode="before"``."""
    kwargs["mode"] = "before"
    return field_validator(*args, **kwargs)


#: A Django REST Framework throttle rate: requests per second, minute, hour or day.
THROTTLE_RATE_PATTERN: Pattern = re.compile(r"^\d+/(s|sec|second|m|min|minute|h|hour|d|day)$")

#: The values that disable a throttle.
THROTTLE_RATE_DISABLED = ("none", "off", "disabled")


def validate_throttle_rate(field_name: str, v: Optional[str], default: Optional[str]) -> Optional[str]:
    """
    Validate a throttle rate of Django REST Framework.

    :param field_name: The name of the setting, for the error message.
    :param v: The rate, e.g. ``120/minute``, or one of :data:`THROTTLE_RATE_DISABLED`.
    :param default: The rate if the value is empty.
    :returns: The rate, or None if the throttle is disabled.
    :raises SmarterConfigurationError: If the value isn't a valid rate.
    """
    if isinstance(v, str) and v.strip().lower() in THROTTLE_RATE_DISABLED:
        return None
    if v is None or str(v).strip() in THE_EMPTY_SET:
        return default
    if not isinstance(v, str):
        raise SmarterConfigurationError(f"{field_name} of type {type(v)} is not a str: {v}")
    value = v.strip().lower()
    if not THROTTLE_RATE_PATTERN.match(value):
        raise SmarterConfigurationError(
            f"{field_name} {v} is not a throttle rate, e.g. 120/minute, or one of {THROTTLE_RATE_DISABLED}."
        )
    return value


def parse_int_setting(
    field_name: str,
    v: object,
    default: object,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> int:
    """
    Convert the value of a setting to an integer.

    :param field_name: The name of the setting, for the error message.
    :param v: The value, an integer or a string.
    :param default: The value if ``v`` is empty or a placeholder.
    :param minimum: The minimum value, or None.
    :param maximum: The maximum value, or None.
    :returns: The integer.
    :raises SmarterConfigurationError: If the value isn't an integer or is out of range.
    """
    if v is None or v in THE_EMPTY_SET or is_missing_value(v):
        v = default
    if isinstance(v, bool):
        raise SmarterConfigurationError(f"{field_name} {v} is a bool, not an integer.")
    if isinstance(v, int):
        value = v
    elif isinstance(v, str):
        try:
            value = int(v)
        except ValueError as e:
            raise SmarterConfigurationError(f"could not validate {field_name}: {v} is not an integer.") from e
    else:
        raise SmarterConfigurationError(f"{field_name} of type {type(v)} is not an integer: {v}")
    if minimum is not None and value < minimum:
        raise SmarterConfigurationError(f"{field_name} {value} must be at least {minimum}.")
    if maximum is not None and value > maximum:
        raise SmarterConfigurationError(f"{field_name} {value} must be at most {maximum}.")
    return value


__all__ = [
    "THROTTLE_RATE_DISABLED",
    "THROTTLE_RATE_PATTERN",
    "before_field_validator",
    "comma_separated",
    "field_default",
    "input_value",
    "is_unset",
    "with_derived_default",
    "parse_int_setting",
    "validate_throttle_rate",
]
