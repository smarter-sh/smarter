"""
Function tools whose parameters are a Pydantic model's JSON Schema.

A function tool tells the LLM the name, purpose and arguments of a function that it may call. Its ``parameters`` are a
JSON Schema. When Smarter answers the call itself, as it does an order's cart tools, the arguments are validated by a
Pydantic model, and :func:`function_tool` builds the tool's ``parameters`` from that same model. The LLM is therefore
told exactly what the code accepts, and a field that is added to the model reaches the tool without a second edit.

Pydantic writes a nested model once, under the schema's ``$defs``, and refers to it with ``{"$ref":
"#/$defs/<Model>"}``. Some providers refuse a ``$ref`` in a tool's parameters, so :func:`inline_refs` replaces each
reference with the definition that it names, and drops ``$defs``. A model that refers to itself, directly or through
another, would never finish inlining, so it is refused.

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
"""The key under which Pydantic writes the definitions of a schema's nested models."""

REF_KEY = "$ref"
"""The key of a reference to one of those definitions."""

REF_PREFIX = "#/$defs/"
"""What a reference starts with, before the definition's name."""

DROPPED_KEYS = ("title",)
"""Keys that Pydantic adds to every schema, which only add tokens to the LLM's request."""


def inline_refs(schema: object, definitions: SmarterDictType, seen: tuple[str, ...] = ()) -> object:
    """
    Return a JSON Schema, or a part of one, with every ``$ref`` replaced by the definition that it names.

    :param schema: The schema, or one of its values: a dict, a list, or anything else, which is returned as it is.
    :param definitions: The schema's ``$defs``.
    :param seen: The names of the definitions that are being inlined around this part, to catch a loop.
    :returns: A copy, with no ``$ref``, no ``$defs`` and no ``title``.
    :raises ValueError: If a definition refers to itself, or a reference names no definition.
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
    Return the definition that a ``{"$ref": ...}`` names, inlined, with the reference's other keys.

    :param schema: The part of the schema that holds the reference, e.g. ``{"$ref": "#/$defs/CartPick"}``. A reference
        may sit beside other keys, e.g. a description, which are kept, and win over the definition's.
    :param definitions: The schema's ``$defs``.
    :param seen: The names of the definitions that are being inlined around it.
    :returns: The definition, with its own references inlined.
    :raises ValueError: If the definition refers to itself, or the reference names no definition.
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
    Return a Pydantic model's JSON Schema, as a function tool's ``parameters``.

    :param model: The model that validates the function's arguments.
    :returns: Its schema, with every nested model inlined, and no titles.
    """
    schema = model.model_json_schema()
    definitions = schema.get(DEFS_KEY, {})
    parameters = inline_refs(schema, definitions)
    if not isinstance(parameters, dict):
        raise ValueError(f"The schema of {model.__name__} is not an object.")
    return parameters


def function_tool(name: str, description: str, model: type[BaseModel]) -> SmarterDictType:
    """
    Return a function tool, as the OpenAI api expects it, whose arguments a Pydantic model validates.

    :param name: The function's name, which the LLM calls it by.
    :param description: What the function does, and when to call it, which the LLM reads.
    :param model: The model of its arguments.
    :returns: The tool: see the module's docstring.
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
    Return the name of a function tool's function, which the LLM calls it by.

    :param tool: A function tool, as the OpenAI api expects it: ``{"type": "function", "function": {"name": ...}}``.
    :returns: The function's name.
    """
    function = tool["function"]
    name = str(function["name"])
    return name


def arguments_of(arguments: Union[SmarterDictType, str, None]) -> SmarterDictType:
    """
    Return a tool call's arguments as a dict.

    :param arguments: The arguments, as a dict, as the JSON text of one, or None.
    :returns: The dict, which is empty for no arguments.
    :raises ValueError: If the text is not a JSON object.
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
    Return what is wrong with a tool call's arguments, one line per problem, for the LLM.

    :param error: Pydantic's error.
    :returns: Each problem, with the field that it is in, e.g. ``quantity: Input should be greater than or equal to 1``.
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
