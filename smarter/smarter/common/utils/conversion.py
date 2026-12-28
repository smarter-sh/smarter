"""
Convert names between camel case and snake case.

Python code and the database use snake case, e.g. ``system_role``. Manifests, the api and the web console use camel
case, e.g. ``systemRole``. The functions in this module translate between them wherever data crosses that boundary, e.g.
when a broker returns a Django model as a manifest.

:func:`to_camel_case` and :func:`to_snake_case` accept a single name, or a dictionary or list whose keys are converted
at every level. The input is never modified. Values are preserved unless ``convert_values`` is True, because a value is
usually data, such as a user's text, and not a name.

:mod:`smarter.common.utils.decorators` applies the same conversions to the return value of a function.
"""

import re
from functools import lru_cache
from typing import Any, TypeVar, Union, overload

from smarter.lib.typing import SmarterDictType

LRU_MAXSIZE = 128  # Default max size for LRU caches in this module
"""
The number of names for which each conversion function caches the result.

The same field names are converted over and over, so nearly every conversion is answered from the cache.
"""

SNAKE_PATTERN = re.compile(r"(?<!^)(?=[A-Z])")
"""Matches the position before each upper case letter, except at the beginning."""

ACRONYM_PATTERN = re.compile(r"([A-Z]+)([A-Z][a-z])")
"""Matches the end of an acronym that is followed by a word, e.g. ``LLMCl`` in ``LLMClient``."""

CAMEL_PATTERN = re.compile(r"([a-z0-9])([A-Z])")
"""Matches a lower case letter or digit that is followed by an upper case letter, e.g. ``rN`` in ``userName``."""


ConvertibleCaseType = Union[str, SmarterDictType, list[Any]]
"""The types that can be converted: a name, or a dictionary or list that contains names."""

ConvertibleCaseT = TypeVar("ConvertibleCaseT", str, SmarterDictType, list[Any])
"""
A type variable for functions that return the same type that they receive.

With it, a type checker knows that converting a string returns a string, and that converting a dictionary returns a
dictionary.
"""


@lru_cache(maxsize=LRU_MAXSIZE)
def _convert_snake_to_camel(name: str) -> str:
    """
    Convert a single name from snake case to camel case.

    :param name: The name, e.g. ``user_name``.
    :returns: The converted name, e.g. ``userName``.
    """
    components = name.split("_")
    return components[0] + "".join(x.title() for x in components[1:])


def _camel_case_list(data: list[Any], convert_values: bool, is_recursive: bool) -> list[Any]:
    """
    Convert the items of a list on behalf of :func:`to_camel_case`.

    :param data: The list.
    :param convert_values: Whether to convert items that are strings.
    :param is_recursive: Whether to convert items that are dictionaries or lists.
    :returns: A converted copy. Items that aren't converted are the same objects as in ``data``.
    """
    converted_items = []
    for item in data:
        converted_item = item
        if isinstance(item, (dict, list)) and is_recursive:
            converted_item = to_camel_case(item, convert_values=convert_values, is_recursive=is_recursive)
        elif isinstance(item, str) and convert_values:
            converted_item = _convert_snake_to_camel(item)
        converted_items.append(converted_item)
    return converted_items


def _camel_case_dict(data: SmarterDictType, convert_values: bool, is_recursive: bool) -> SmarterDictType:
    """
    Convert the keys of a dictionary on behalf of :func:`to_camel_case`.

    :param data: The dictionary. Keys that aren't strings are preserved.
    :param convert_values: Whether to also convert values that are strings.
    :param is_recursive: Whether to convert values that are dictionaries or lists.
    :returns: A converted copy.
    """
    retval = {}
    for key, value in data.items():
        key = _convert_snake_to_camel(key) if isinstance(key, str) else key
        if isinstance(value, dict) and is_recursive:
            value = to_camel_case(data=value, convert_values=convert_values, is_recursive=is_recursive)
        elif isinstance(value, list) and is_recursive:
            value = to_camel_case(data=value, convert_values=convert_values, is_recursive=is_recursive)
        elif convert_values and isinstance(value, str):
            value = _convert_snake_to_camel(value)
        retval[key] = value
    return retval


# pylint: disable=W0613
@overload
def to_camel_case(data: str, convert_values: bool = False, is_recursive: bool = True) -> str: ...


@overload
def to_camel_case(
    data: SmarterDictType, convert_values: bool = False, is_recursive: bool = True
) -> SmarterDictType: ...


@overload
def to_camel_case(data: list[Any], convert_values: bool = False, is_recursive: bool = True) -> list[Any]: ...


def to_camel_case(
    data: ConvertibleCaseType, convert_values: bool = False, is_recursive: bool = True
) -> ConvertibleCaseType:
    """
    Convert snake case names to camel case.

    Use this function to return data to a client, e.g. in the response of a broker.

    .. code-block:: python

        to_camel_case("user_name")
        # "userName"

        to_camel_case({"user_name": "jane", "home_address": {"postal_code": "V6T 1Z4"}})
        # {"userName": "jane", "homeAddress": {"postalCode": "V6T 1Z4"}}

    By default, only the keys of dictionaries are converted. Pass ``convert_values=True`` if the values are names too,
    such as a list of field names:

    .. code-block:: python

        to_camel_case(["first_name", "last_name"], convert_values=True)
        # ["firstName", "lastName"]

    :param data: A name, or a dictionary or list. A value of any other type is returned unchanged.
    :param convert_values: Whether to also convert the strings among the values of dictionaries and the items of lists.
    :param is_recursive: Whether to convert nested dictionaries and lists. If False, only the first level is converted.
    :returns: A converted copy, of the same type as ``data``.
    """
    if isinstance(data, str):
        return _convert_snake_to_camel(data)
    elif isinstance(data, list):
        return _camel_case_list(data, convert_values=convert_values, is_recursive=is_recursive)
    elif isinstance(data, dict):
        return _camel_case_dict(data, convert_values=convert_values, is_recursive=is_recursive)
    else:
        return data  # Return the original data if it's not a string, dict, or list, without raising an error.


@lru_cache(maxsize=LRU_MAXSIZE)
def _convert_camel_to_snake(name: str):
    """
    Convert a single name from camel case or Pascal case to snake case.

    Acronyms are separated from the word that follows before the other words are split. Otherwise, ``LLMClient`` would
    become ``llmclient``.

    :param name: The name, e.g. ``LLMClient``.
    :returns: The converted name, e.g. ``llm_client``.
    """
    name = name.replace(" ", "_").replace("-", "_")

    # Split acronym boundaries such as `LLMClient` -> `LLM_Client` before the general camelCase split.
    name = re.sub(ACRONYM_PATTERN, r"\1_\2", name)
    name = re.sub(CAMEL_PATTERN, r"\1_\2", name).lower()
    return re.sub(r"_+", "_", name)


def _snake_case_list(data: list[Any], convert_values: bool, is_recursive: bool) -> list[Any]:
    """
    Convert the items of a list on behalf of :func:`to_snake_case`.

    :param data: The list.
    :param convert_values: Whether to convert items that are strings.
    :param is_recursive: Whether to convert items that are dictionaries or lists.
    :returns: A converted copy. Items that aren't converted are the same objects as in ``data``.
    """
    converted_items = []
    for item in data:
        converted_item = item
        if isinstance(item, (dict, list)) and is_recursive:
            converted_item = to_snake_case(item, convert_values=convert_values, is_recursive=is_recursive)
        elif isinstance(item, str) and convert_values:
            converted_item = _convert_camel_to_snake(item)
        converted_items.append(converted_item)
    return converted_items


def _snake_case_dict(data: SmarterDictType, convert_values: bool, is_recursive: bool) -> SmarterDictType:
    """
    Convert the keys of a dictionary on behalf of :func:`to_snake_case`.

    :param data: The dictionary. Keys that aren't strings are preserved.
    :param convert_values: Whether to also convert values that are strings.
    :param is_recursive: Whether to convert values that are dictionaries or lists.
    :returns: A converted copy.
    """
    retval = {}
    for key, value in data.items():
        key = _convert_camel_to_snake(key) if isinstance(key, str) else key
        if isinstance(value, dict) and is_recursive:
            value = to_snake_case(data=value, convert_values=convert_values, is_recursive=is_recursive)
        elif isinstance(value, list) and is_recursive:
            value = to_snake_case(data=value, convert_values=convert_values, is_recursive=is_recursive)
        elif convert_values and isinstance(value, str):
            value = _convert_camel_to_snake(value)
        retval[key] = value
    return retval


@overload
def to_snake_case(data: str, convert_values: bool = False, is_recursive: bool = True) -> str: ...


@overload
def to_snake_case(
    data: SmarterDictType, convert_values: bool = False, is_recursive: bool = True
) -> SmarterDictType: ...


@overload
def to_snake_case(data: list[Any], convert_values: bool = False, is_recursive: bool = True) -> list[Any]: ...


def to_snake_case(
    data: ConvertibleCaseType, convert_values: bool = False, is_recursive: bool = True
) -> ConvertibleCaseType:
    """
    Convert camel case and Pascal case names to snake case.

    Use this function to convert data from a manifest or a client to the names of Python and Django, e.g. the fields of
    a model.

    .. code-block:: python

        to_snake_case("userName")
        # "user_name"

        to_snake_case({"userName": "jane", "homeAddress": {"postalCode": "V6T 1Z4"}})
        # {"user_name": "jane", "home_address": {"postal_code": "V6T 1Z4"}}

    An acronym is treated as one word, and spaces and hyphens become underscores:

    .. code-block:: python

        to_snake_case("LLMClient")   # "llm_client"
        to_snake_case("Order-Date")  # "order_date"

    .. caution::

        If two keys of a dictionary have the same snake case form, e.g. ``userName`` and ``user_name``, the result
        contains only the value of the last one.

    :param data: A name, or a dictionary or list. A value of any other type is returned unchanged.
    :param convert_values: Whether to also convert the strings among the values of dictionaries and the items of lists.
    :param is_recursive: Whether to convert nested dictionaries and lists. If False, only the first level is converted.
    :returns: A converted copy, of the same type as ``data``.
    """

    if isinstance(data, str):
        return _convert_camel_to_snake(data)
    elif isinstance(data, list):
        return _snake_case_list(data, convert_values=convert_values, is_recursive=is_recursive)
    elif isinstance(data, dict):
        return _snake_case_dict(data, convert_values=convert_values, is_recursive=is_recursive)
    else:
        return data  # Return the original data if it's not a string, dict, or list, without raising an error.


def search_replace(
    data: Union[SmarterDictType, list[Any]], replace_str: str, with_str: str
) -> Union[SmarterDictType, list[Any]]:
    """
    Replace a string in the keys of a dictionary, at every level.

    It renames a term in serialized data, e.g. after a kind of resource is renamed. Values are preserved.

    .. code-block:: python

        search_replace({"chatbot_id": 1, "items": [{"chatbot_name": "chatbot"}]}, "chatbot", "llmclient")
        # {"llmclient_id": 1, "items": [{"llmclient_name": "chatbot"}]}

    The string is replaced wherever it occurs in a key. A key that consists only of the string is also replaced if it
    differs in case or underscores, e.g. ``ChatBot``.

    :param data: The dictionary or list.
    :param replace_str: The string to replace.
    :param with_str: The replacement.
    :returns: A converted copy.
    :raises ValueError: If ``data`` is neither a dictionary nor a list.
    """
    retval: Union[SmarterDictType, list[Any]]
    if isinstance(data, dict):
        retval = {}
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                value = search_replace(value, replace_str, with_str)
            if replace_str in key:
                key = key.replace(replace_str, with_str)
            if key.lower().replace("_", "") == replace_str.lower().replace("_", ""):
                key = with_str
            retval[key] = value
    elif isinstance(data, list):
        retval = [
            search_replace(item, replace_str, with_str) if isinstance(item, (dict, list)) else item for item in data
        ]
    else:
        raise ValueError("Input data must be a dictionary or a list.")
    return retval


__all__ = [
    "to_snake_case",
    "to_camel_case",
    "search_replace",
    "ConvertibleCaseType",
]
