"""
Generate the definitions of function tools from Pydantic models.

The ``parameters`` of a function tool are a JSON Schema. For the tools that Smarter implements itself, such as the cart
tools of an order, a Pydantic model validates the arguments of a tool call. :func:`function_tool` generates the
``parameters`` from the same model, so the definition always matches the validation.

Pydantic writes the schemas of nested models under ``$defs`` and refers to them with ``$ref``. Some providers don't
support ``$ref`` in tool parameters, so :func:`inline_refs` replaces each reference with its definition. Recursive
models can't be inlined and raise an error.

For example, ``function_tool("smarter_cart_remove_line", "Removes a line of the cart.", CartLineRemoval)`` returns:

.. code-block:: python

    {
        "type": "function",
        "function": {
            "name": "smarter_cart_remove_line",
            "description": "Removes a line of the cart.",
            "parameters": {
                "type": "object",
                "properties": {"lineId": {"type": "integer", "description": "..."}},
                "required": ["lineId"],
                "additionalProperties": False,
            },
        },
    }
"""

from typing import Union

from pydantic import BaseModel, ValidationError

from smarter.lib import json
from smarter.lib.typing import SmarterDictType

DEFS_KEY = "$defs"
"""The key of a JSON Schema's definitions."""

REF_KEY = "$ref"
"""The key of a reference to a definition."""

REF_PREFIX = "#/$defs/"
"""The prefix of a reference, which precedes the name of the definition."""

DROPPED_KEYS = ("title",)
"""Keys that are omitted from the schema because they only increase the number of tokens."""


def inline_refs(schema: object, definitions: SmarterDictType, seen: tuple[str, ...] = ()) -> object:
    """
    Return a copy of a JSON Schema in which every ``$ref`` is replaced by its definition.

    :param schema: The schema, or any value within one. Values other than dicts and lists are returned unchanged.
    :param definitions: The ``$defs`` of the schema.
    :param seen: The names of the enclosing definitions, by which recursion is detected.
    :returns: The copy, without ``$ref``, ``$defs`` and ``title``.
    :raises ValueError: If a definition is recursive, or a reference has no definition.
    """
    if isinstance(schema, list):
        items = []
        for item in schema:
            items.append(inline_refs(item, definitions, seen))
        return items
    if not isinstance(schema, dict):
        return schema
    if isinstance(schema.get(REF_KEY), str):
        return inline_reference(schema, definitions, seen)
    inlined = {}
    for key, value in schema.items():
        if key == DEFS_KEY or key in DROPPED_KEYS:
            continue
        inlined[key] = inline_refs(value, definitions, seen)
    return inlined


def inline_reference(schema: SmarterDictType, definitions: SmarterDictType, seen: tuple[str, ...]) -> object:
    """
    Return the definition to which a ``$ref`` refers, with its own references inlined.

    :param schema: The part of the schema that contains the reference, e.g. ``{"$ref": "#/$defs/CartPick"}``. Other keys
        beside the reference, such as a description, override those of the definition.
    :param definitions: The ``$defs`` of the schema.
    :param seen: The names of the enclosing definitions.
    :returns: The definition.
    :raises ValueError: If the definition is recursive, or doesn't exist.
    """
    reference = str(schema[REF_KEY])
    # a reference is the text "#/$defs/" followed by the definition's name, e.g. "#/$defs/CartPick".
    name = reference.removeprefix(REF_PREFIX)
    if name in seen:
        raise ValueError(f"{name} refers to itself, so it can't be inlined.")
    if name not in definitions:
        raise ValueError(f"{reference} names no definition.")
    definition = inline_refs(definitions[name], definitions, seen + (name,))
    if not isinstance(definition, dict):
        return definition
    merged = dict(definition)
    for key, value in schema.items():
        if key != REF_KEY:
            merged[key] = inline_refs(value, definitions, seen)
    return merged


def model_parameters(model: type[BaseModel]) -> SmarterDictType:
    """
    Return the JSON Schema of a Pydantic model as the ``parameters`` of a function tool.

    :param model: The model that validates the arguments of the function.
    :returns: The schema, without references and titles.
    :raises ValueError: If the model is recursive, or its schema isn't an object.
    """
    schema = model.model_json_schema()
    definitions = schema.get(DEFS_KEY, {})
    parameters = inline_refs(schema, definitions)
    if not isinstance(parameters, dict):
        raise ValueError(f"The schema of {model.__name__} is not an object.")
    return parameters


def function_tool(name: str, description: str, model: type[BaseModel]) -> SmarterDictType:
    """
    Return the definition of a function tool.

    :param name: The name of the function.
    :param description: The description of the function, from which the LLM determines when to call it.
    :param model: The model that validates the arguments of the function.
    :returns: The tool definition.
    """
    tool = {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": model_parameters(model),
        },
    }
    return tool


def function_name_of(tool: SmarterDictType) -> str:
    """
    Return the name of a function tool's function.

    :param tool: The tool definition.
    :returns: The name.
    """
    function = tool["function"]
    name = str(function["name"])
    return name


def arguments_of(arguments: Union[SmarterDictType, str, None]) -> SmarterDictType:
    """
    Return the arguments of a tool call as a dict.

    :param arguments: The arguments, as a dict or as JSON text, or None.
    :returns: The arguments, or an empty dict if there are none.
    :raises ValueError: If the text isn't a JSON object.
    """
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        return arguments
    if not arguments.strip():
        return {}
    parsed = json.loads(arguments)
    if not isinstance(parsed, dict):
        raise ValueError("The arguments are not a JSON object.")
    return parsed


def validation_errors(error: ValidationError) -> list[str]:
    """
    Return the errors of invalid tool call arguments as messages for the LLM.

    :param error: The validation error.
    :returns: One message per error, prefixed with the field, e.g.
        ``quantity: Input should be greater than or equal to 1``.
    """
    errors = []
    for problem in error.errors():
        location = ".".join(str(part) for part in problem["loc"])
        if location:
            errors.append(f"{location}: {problem['msg']}")
        else:
            errors.append(problem["msg"])
    return errors


__all__ = [
    "arguments_of",
    "function_name_of",
    "function_tool",
    "inline_reference",
    "inline_refs",
    "model_parameters",
    "validation_errors",
]
