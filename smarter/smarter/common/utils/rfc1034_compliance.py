"""Conversion between names and DNS labels (RFC 1034)."""

import re
from functools import lru_cache

from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

LRU_MAXSIZE = 128  # Default max size for LRU caches in this module


@lru_cache(maxsize=LRU_MAXSIZE)
def rfc1034_compliant_str(val) -> str:
    """
    Convert a name to a DNS label (RFC 1034).

    The name is converted to lower case, underscores become hyphens, other invalid characters are removed, and the
    result is truncated to 63 characters. Different names can have the same label.

    .. code-block:: python

        rfc1034_compliant_str("My_LLMClient_2025")  # "my-llmclient-2025"
        rfc1034_compliant_str("My@Bot!_Name")       # "mybot-name"

    :param val: The name.
    :returns: The label.
    :raises SmarterValueError: If the value isn't a string, or has no valid characters.
    """
    if not isinstance(val, str):
        raise SmarterValueError(f"Could not generate RFC 1034 compliant name from {type(val)}")
    # Replace underscores with hyphens
    label = val.lower().replace("_", "-")
    # Remove invalid characters
    label = re.sub(r"[^a-z0-9-]", "", label)
    # Remove leading/trailing hyphens
    label = label.strip("-")
    # Truncate to 63 characters
    if label:
        return label[:63]
    else:
        raise SmarterValueError("Could not generate RFC 1034 compliant name from empty string")


@lru_cache(maxsize=LRU_MAXSIZE)
def rfc1034_compliant_to_snake(val) -> str:
    """
    Replace the hyphens in a DNS label with underscores.

    .. code-block:: python

        rfc1034_compliant_to_snake("my-llmclient-2025")  # "my_llmclient_2025"

    :param val: The DNS label.
    :returns: The name in snake case.
    :raises SmarterValueError: If the value isn't a string.
    """
    logger.debug("called")
    if not isinstance(val, str):
        raise SmarterValueError(f"Could not convert RFC 1034 compliant name from {type(val)}")
    # Replace hyphens with underscores
    name = val.replace("-", "_")
    return name


__all__ = [
    "rfc1034_compliant_str",
    "rfc1034_compliant_to_snake",
]
