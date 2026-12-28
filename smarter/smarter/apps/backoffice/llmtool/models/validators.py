"""
Validates a plugin's ``parameters``: the JSON Schema of what the LLM gives when it calls the plugin's tool.

:func:`validate_openai_parameters_dict` is the validator of
:class:`~smarter.apps.backoffice.llmtool.models.PluginDataBase`'s ``parameters`` field. It accepts what OpenAI's
function calling does, so that a mistake is found when the plugin is applied, rather than when an LLM is prompted.
"""

import ast

from smarter.lib.typing import SmarterDictType

from .exceptions import PluginDataValueError


def validate_openai_parameters_dict(value):
    """
    Validates that the provided value is a dictionary matching the OpenAI parameters schema.

    **Example schema:**

    .. code-block:: python

        {
            'type': 'object',
            'properties': {
                'max_cost': {
                    'type': 'float',
                    'description': 'the maximum cost that a student is willing to pay for a course.'
                },
                'description': {
                    'type': 'string',
                    'description': 'areas of specialization for courses in the catalogue.',
                    'enum': ['AI', 'mobile', 'web', 'database', 'network', 'neural networks']
                }
            },
            'required': ['max_cost'],
            'additionalProperties': False
        }

    :param value: The value to validate. Should be a dict or a string representation of a dict.
    :raises PluginDataValueError: If the value is not a valid parameters dictionary.
    """
    # pylint: disable=C0415
    from .plugin_data_sql import PluginDataSql

    if value is None:
        return None
    value = _parameters_dict(value)

    # validations
    _validate_required(value)

    # validate each property. _validate_required() checked that properties is a dict.
    properties = value["properties"]
    valid_types = PluginDataSql.DataTypes.all()
    for key, property_schema in properties.items():
        _validate_property(key, property_schema, valid_types)


def _parameters_dict(value: object) -> SmarterDictType:
    """
    Return the parameters as a dict, parsing them if they are the text of a Python dict.

    :param value: The parameters, a dict or the text of one, e.g. ``"{'properties': {}, 'required': []}"``.
    :returns: The parameters dict.
    :raises PluginDataValueError: If the value is not a dict, nor the text of one.
    """
    if isinstance(value, str):
        try:
            # ast.literal_eval reads text written as a Python literal, such as a dict, without
            # running any code in it.
            value = ast.literal_eval(value)
        except (SyntaxError, ValueError) as e:
            raise PluginDataValueError(f"This field must be a valid dict. received: {value}") from e

    if not isinstance(value, dict):
        raise PluginDataValueError(f"This field must contain valid dicts. received: {value}")
    return value


def _validate_required(value: SmarterDictType) -> None:
    """
    Validate the ``properties`` and ``required`` keys of the parameters dict.

    :param value: The parameters dict.
    :raises PluginDataValueError: If either key is missing, ``properties`` is not a dict, ``required`` is not a
        list of strings, or a required parameter is not in ``properties``.
    """
    if "properties" not in value.keys():
        raise PluginDataValueError("data parameters missing 'properties' key.")
    # the required parameters are looked up in properties, below.
    if not isinstance(value["properties"], dict):
        raise PluginDataValueError("data parameters 'properties' must be a dictionary.")
    if "required" not in value.keys():
        raise PluginDataValueError("data parameters missing 'required' key.")
    if not isinstance(value["required"], list):
        raise PluginDataValueError("data parameters 'required' must be a list.")
    for item in value["required"]:
        if not isinstance(item, str):
            raise PluginDataValueError("data parameters 'required' items must be strings.")
        if not value["properties"].get(item):
            raise PluginDataValueError(
                f"data parameters 'required' item '{item}' does not exist as a 'properties' dict."
            )


def _validate_property(key: str, value: SmarterDictType, valid_types: list[str]) -> None:
    """
    Validate one parameter's entry in the ``properties`` dict.

    :param key: The parameter's name.
    :param value: The parameter's schema, e.g. ``{"type": "string", "description": "..."}``.
    :param valid_types: The data types that a parameter may have.
    :raises PluginDataValueError: If the name is not a string, the schema is not a dict, has a key
        other than type, enum, description and default, lacks a type or a description, has an invalid
        type, or has a default that is not of its type.
    """
    if not isinstance(key, str):
        raise PluginDataValueError("data parameters 'properties' keys must be strings.")
    if not isinstance(value, dict):
        raise PluginDataValueError(f"data parameters 'properties' value for key '{key}' must be a dictionary.")

    for k, _ in value.items():
        valid_keys = ["type", "enum", "description", "default"]
        if k not in valid_keys:
            raise PluginDataValueError(
                f"data parameters 'properties' key '{k}' is not a valid key. Valid keys are: {valid_keys}"
            )

    if "type" not in value:
        raise PluginDataValueError(f"data parameters 'properties' value for key '{key}' missing 'type' key.")
    if value["type"] not in valid_types:
        raise PluginDataValueError(
            f"data parameters 'properties' value for key '{key}' invalid 'type': {value['type']}"
        )
    if "description" not in value:
        raise PluginDataValueError(f"data parameters 'properties' value for key '{key}' missing 'description' key.")
    if "default" in value and value["default"] is not None:
        _validate_property_default(key, value["type"], value["default"])


DEFAULT_TYPES: dict[str, tuple[tuple[type, ...], str]] = {
    "string": ((str,), "a string"),
    "number": ((int, float), "a number"),
    "boolean": ((bool,), "a boolean"),
    "array": ((list,), "an array"),
    "object": ((dict,), "an object"),
}
"""
The Python types that a parameter's default may have, by the parameter's type, and how.

the error message names them. A parameter of any other type may have a default of any type.
"""


def _validate_property_default(key: str, data_type: str, default: object) -> None:
    """
    Validate that a parameter's default value is of the parameter's type.

    :param key: The parameter's name.
    :param data_type: The parameter's type, e.g. ``string``.
    :param default: The parameter's default value, which is not None.
    :raises PluginDataValueError: If the default is not of the type.
    """
    if data_type not in DEFAULT_TYPES:
        return
    python_types, type_name = DEFAULT_TYPES[data_type]
    if not isinstance(default, python_types):
        raise PluginDataValueError(f"data parameters 'properties' value for key '{key}' 'default' must be {type_name}.")
