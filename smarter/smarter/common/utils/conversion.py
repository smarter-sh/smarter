"""Conversion of strings, and the keys of dictionaries, between camel case and snake case."""

import re
from functools import lru_cache
from typing import Any, TypeVar, Union, overload

from smarter.lib.typing import SmarterDictType

LRU_MAXSIZE = 128  # Default max size for LRU caches in this module
SNAKE_PATTERN = re.compile(r"(?<!^)(?=[A-Z])")
ACRONYM_PATTERN = re.compile(r"([A-Z]+)([A-Z][a-z])")
CAMEL_PATTERN = re.compile(r"([a-z0-9])([A-Z])")


ConvertibleCaseType = Union[str, SmarterDictType, list[Any]]
"""The types that the conversion functions accept."""

ConvertibleCaseT = TypeVar("ConvertibleCaseT", str, SmarterDictType, list[Any])
"""The type of the argument of a conversion function, which is also its return type."""


@lru_cache(maxsize=LRU_MAXSIZE)
def _convert_snake_to_camel(name: str) -> str:
    components = name.split("_")
    return components[0] + "".join(x.title() for x in components[1:])


def _camel_case_list(data: list[Any], convert_values: bool, is_recursive: bool) -> list[Any]:
    """
    Convert the items of a list for :func:`to_camel_case`.

    :param data: The list.
    :param convert_values: Whether to convert strings.
    :param is_recursive: Whether to convert nested dictionaries and lists.
    :returns: The converted copy.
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
    Convert the keys of a dictionary for :func:`to_camel_case`.

    :param data: The dictionary.
    :param convert_values: Whether to convert string values too.
    :param is_recursive: Whether to convert nested dictionaries and lists.
    :returns: The converted copy.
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
    Convert a string, or the keys of a dictionary, from snake case to camel case.

    .. code-block:: python

        to_camel_case("user_name")                                     # "userName"
        to_camel_case({"user_name": "first_name"})                     # {"userName": "first_name"}
        to_camel_case({"user_name": "first_name"}, convert_values=True)  # {"userName": "firstName"}
        to_camel_case(["first_name"], convert_values=True)             # ["firstName"]

    :param data: The string, dictionary or list. A value of any other type is returned unchanged.
    :param convert_values: Whether to also convert the string values of dictionaries and lists.
    :param is_recursive: Whether to convert nested dictionaries and lists.
    :returns: The converted data, of the same type.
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
    name = name.replace(" ", "_").replace("-", "_")

    # Split acronym boundaries such as `LLMClient` -> `LLM_Client` before the general camelCase split.
    name = re.sub(ACRONYM_PATTERN, r"\1_\2", name)
    name = re.sub(CAMEL_PATTERN, r"\1_\2", name).lower()
    return re.sub(r"_+", "_", name)


def _snake_case_list(data: list[Any], convert_values: bool, is_recursive: bool) -> list[Any]:
    """
    Convert the items of a list for :func:`to_snake_case`.

    :param data: The list.
    :param convert_values: Whether to convert strings.
    :param is_recursive: Whether to convert nested dictionaries and lists.
    :returns: The converted copy.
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
    Convert the keys of a dictionary for :func:`to_snake_case`.

    :param data: The dictionary.
    :param convert_values: Whether to convert string values too.
    :param is_recursive: Whether to convert nested dictionaries and lists.
    :returns: The converted copy.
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
    Convert a string, or the keys of a dictionary, from camel case or Pascal case to snake case.

    Spaces and hyphens become underscores, consecutive underscores are merged, and acronyms are kept together, e.g.
    ``LLMClient`` becomes ``llm_client``.

    .. code-block:: python

        to_snake_case("userName")                              # "user_name"
        to_snake_case({"userName": "firstName"})               # {"user_name": "firstName"}
        to_snake_case(["firstName"], convert_values=True)      # ["first_name"]

    .. caution::

        Different keys can have the same snake case form, e.g. ``userName`` and ``user_name``. The value of the last one is kept.

    :param data: The string, dictionary or list. A value of any other type is returned unchanged.
    :param convert_values: Whether to also convert the string values of dictionaries and lists.
    :param is_recursive: Whether to convert nested dictionaries and lists.
    :returns: The converted data, of the same type.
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
    Replace a string in the keys of a dictionary, including those of nested dictionaries and lists.

    A key that equals ``replace_str``, regardless of case and underscores, is replaced entirely. Values aren't changed.

    :param data: The dictionary or list.
    :param replace_str: The string to replace.
    :param with_str: The replacement.
    :returns: The converted copy.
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
