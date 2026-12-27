"""
Convert the names of resources to host names.

The name of a resource becomes part of a domain, e.g. an LLMClient that is named ``my_llmclient`` is served at
``my-llmclient.<account number>.api.example.com``. Each part of a domain, a DNS label, can contain only letters, digits
and hyphens, and at most 63 characters, as `RFC 1034 <https://datatracker.ietf.org/doc/html/rfc1034#section-3.5>`__
specifies. The names of resources are in snake case, and underscores aren't valid in a label.

:func:`rfc1034_compliant_str` creates the label from a name, and :func:`rfc1034_compliant_to_snake` restores the name
from the label of an incoming request.
"""

import re
from functools import lru_cache

from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

LRU_MAXSIZE = 128  # Default max size for LRU caches in this module
"""The number of names for which each function caches the result."""


@lru_cache(maxsize=LRU_MAXSIZE)
def rfc1034_compliant_str(val) -> str:
    """
    Convert a name to a DNS label.

    The name is converted to lower case, and underscores become hyphens. All other characters that aren't valid in a
    label are removed, as are hyphens at the beginning and end. The result is truncated to 63 characters.

    .. code-block:: python

        rfc1034_compliant_str("My_LLMClient_2025")  # "my-llmclient-2025"
        rfc1034_compliant_str("My@Bot!_Name")       # "mybot-name"

    .. caution::

        Different names can result in the same label, e.g. ``my_bot`` and ``My-Bot``. The caller must ensure that the
        resulting host name is unique.

    :param val: The name.
    :returns: The label.
    :raises SmarterValueError: If the value isn't a string, or has no characters that are valid in a label.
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
    Convert a DNS label to a name in snake case.

    It is the inverse of :func:`rfc1034_compliant_str` for a name that consists of lower case letters, digits and
    underscores, which is the format of resource names in a manifest.

    .. code-block:: python

        rfc1034_compliant_to_snake("my-llmclient-2025")  # "my_llmclient_2025"

    :param val: The label.
    :returns: The name, in which the hyphens are replaced by underscores.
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
