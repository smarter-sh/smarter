"""
Provide the functions with which the settings validate their values and derive their defaults.

The modules in :mod:`smarter.common.conf.settings` have the same needs over and over: to replace an empty value with the
default, to convert text to a number or a list, and to base a default on another setting. The functions fall into three
groups:

- **Defaults of a field**: :func:`field_default` and :func:`has_field`.
- **Defaults that depend on other fields**: :func:`input_value`, :func:`is_unset` and :func:`with_derived_default`,
  which a model validator calls before Pydantic validates the fields.
- **Conversion and validation**: :func:`comma_separated`, :func:`parse_int_setting` and :func:`validate_throttle_rate`.

The following example declares a setting with a validator:

.. code-block:: python

    class ExampleSettings(BaseModel):
        example_timeout: int = Field(30, description="The timeout in seconds.")

        @before_field_validator("example_timeout")
        def validate_example_timeout(cls, v):
            return parse_int_setting("example_timeout", v, field_default(cls, "example_timeout"), minimum=1)

    ExampleSettings(example_timeout="").example_timeout
    # 30

An invalid value raises a :class:`~smarter.common.exceptions.SmarterConfigurationError`, which prevents the platform
from starting. The message names the setting.
"""

import re
from typing import Any, Optional, Pattern, Union

from pydantic import BaseModel, field_validator

from smarter.common.exceptions import SmarterConfigurationError

from .const import THE_EMPTY_SET
from .env import is_missing_value


def field_default(model: Union[type[BaseModel], BaseModel], field_name: str) -> Any:
    """
    Return the default of a setting.

    A validator calls this function to replace an empty value. The default is thus declared only once, on the field.

    :param model: The class that declares the field. In a validator, this is ``cls``, which type checkers regard as an
        instance.
    :param field_name: The name of the field, e.g. ``debug_mode``.
    :returns: The default. If the field has a default factory, the factory is called.
    :raises KeyError: If the class doesn't have the field.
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
    Return whether a class has a setting.

    A group of settings can depend on a field of another group, such as ``environment``. The complete
    :class:`~smarter.common.conf.settings.Settings` class has all fields, but the unit tests also validate the class of
    a single group, which doesn't.

    :param model: The settings class, or the class of a group.
    :param field_name: The name of the field, e.g. ``environment``.
    :returns: True if the class declares or inherits the field.
    """
    if isinstance(model, BaseModel):
        model_class = type(model)
    else:
        model_class = model
    fields = model_class.model_fields
    return field_name in fields


def is_unset(data: object, field_name: str) -> bool:
    """
    Return whether the operator hasn't provided a value for a setting.

    :param data: The input data of all settings, which a model validator with ``mode="before"`` receives.
    :param field_name: The name of the field.
    :returns: True if the field is absent, or if its value is one of :data:`~smarter.common.conf.const.THE_EMPTY_SET`.
        False if the data isn't a dictionary.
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
    Return the value that a setting is going to have, before it is validated.

    A model validator uses it to read a setting on which the default of another one depends, e.g. the root domain.

    :param model: The settings class, or the class of a group.
    :param data: The input data of all settings, which a model validator with ``mode="before"`` receives.
    :param field_name: The name of the field.
    :returns: The input value, or the default of the field if it is unset. The value may still be invalid.
    """
    if is_unset(data, field_name):
        return field_default(model, field_name)
    assert isinstance(data, dict)
    return data[field_name]


def with_derived_default(data: object, field_name: str, value: object) -> object:
    """
    Provide a default for a setting that depends on other settings.

    A value that the operator has set always takes precedence:

    .. code-block:: python

        with_derived_default({}, "smtp_host", "smtp.example.com")
        # {"smtp_host": "smtp.example.com"}

        with_derived_default({"smtp_host": "mail.example.com"}, "smtp_host", "smtp.example.com")
        # {"smtp_host": "mail.example.com"}

    :param data: The input data of all settings, which a model validator with ``mode="before"`` receives.
    :param field_name: The name of the field.
    :param value: The derived default.
    :returns: A copy of the data that includes the default, or ``data`` itself if the field has a value.
    """
    if not is_unset(data, field_name):
        return data
    assert isinstance(data, dict)
    derived = dict(data)
    derived[field_name] = value
    return derived


def comma_separated(v: Any) -> Any:
    """
    Split the text of a list setting at its commas.

    .. code-block:: python

        comma_separated("a.com, b.com,")  # ["a.com", "b.com"]
        comma_separated(["a.com"])        # ["a.com"]

    :param v: The input value.
    :returns: The items, without surrounding whitespace and without empty items. A value that isn't a string is returned
        unchanged.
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
    """
    Declare a validator that receives the value of a setting before Pydantic converts it.

    It is Pydantic's ``field_validator`` with ``mode="before"``. The validators of the settings need the original text,
    because an empty string is replaced with the default, whereas Pydantic would reject it, e.g. as an invalid integer.

    :param args: The names of the fields that the validator applies to.
    :param kwargs: Other options of ``field_validator``.
    :returns: The decorator.
    """
    kwargs["mode"] = "before"
    return field_validator(*args, **kwargs)


THROTTLE_RATE_PATTERN: Pattern = re.compile(r"^\d+/(s|sec|second|m|min|minute|h|hour|d|day)$")
"""
Matches a throttle rate of Django REST Framework, e.g. ``120/minute``.

A rate is a number of requests per second, minute, hour or day.
"""

THROTTLE_RATE_DISABLED = ("none", "off", "disabled")
"""The values with which an operator disables a throttle."""


def validate_throttle_rate(field_name: str, v: Optional[str], default: Optional[str]) -> Optional[str]:
    """
    Validate a setting that limits the number of requests in a period.

    .. code-block:: python

        validate_throttle_rate("api_rate", "120/Minute", None)  # "120/minute"
        validate_throttle_rate("api_rate", "", "60/minute")     # "60/minute"
        validate_throttle_rate("api_rate", "off", "60/minute")  # None

    Django REST Framework reports an invalid rate only when it receives a request. This function reports it on startup.

    :param field_name: The name of the setting, for the error message.
    :param v: The rate, or one of :data:`THROTTLE_RATE_DISABLED`.
    :param default: The rate if the value is empty.
    :returns: The rate in lower case, or None if the throttle is disabled.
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
    Convert the value of a setting to an integer, and verify its range.

    .. code-block:: python

        parse_int_setting("smtp_port", "465", 587, minimum=1, maximum=65535)  # 465
        parse_int_setting("smtp_port", "", 587, minimum=1, maximum=65535)     # 587

    :param field_name: The name of the setting, for the error message.
    :param v: The value, an integer or its text.
    :param default: The result if the value is empty or a placeholder.
    :param minimum: The smallest permitted value, or None if there is none.
    :param maximum: The largest permitted value, or None if there is none.
    :returns: The integer.
    :raises SmarterConfigurationError: If the value isn't an integer, or is out of range. A boolean isn't accepted,
        although Python regards it as an integer.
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
