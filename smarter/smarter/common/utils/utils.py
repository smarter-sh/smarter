"""General-purpose functions: hashes, masking of sensitive values, encryption keys and boolean environment variables."""

import asyncio
import hashlib
import os
import random
import warnings
from functools import lru_cache
from typing import Optional, Union
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from warnings import deprecated

from cryptography.fernet import Fernet

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

LRU_MAXSIZE = 128  # Default max size for LRU caches in this module

#: Query parameters whose values grant access to something, and so are masked by :func:`mask_url_query`.
SENSITIVE_QUERY_PARAMETERS: tuple[str, ...] = ("session_key",)


ENVIRONMENT_VARIABLE_PREFIX = "SMARTER_"
"""
The prefix of Smarter's environment variables, e.g. ``SMARTER_PLATFORM_ROOT_DOMAIN``.

The prefix doesn't change if the product is rebranded with ``SMARTER_PLATFORM_BRANDING_APP_NAME``.
:func:`smarter.common.conf.env.get_env` accepts names with and without it.
"""


def is_async_context():
    """Return whether the current thread is running an asyncio event loop."""
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def hash_factory(length: int = 16) -> str:
    """
    Return a random hexadecimal string.

    The string isn't cryptographically secure. Use :mod:`secrets` for tokens and keys.

    :param length: The length of the string, up to 64.
    :returns: The string, e.g. ``a3f9c1e2b4d5f6a7``.
    """
    return hashlib.sha256(str(random.getrandbits(256)).encode("utf-8")).hexdigest()[:length]


def mask_email(email: Optional[str], mask_char: str = "*") -> str:
    """
    Mask an email address for logging.

    The domain and the first character of the local part stay visible, so that accounts can be distinguished in the log.

    .. code-block:: python

        mask_email("jane.doe@example.com")  # "j****@example.com"

    :param email: The email address.
    :param mask_char: The character that replaces the others.
    :returns: The masked address, or an empty string if ``email`` is empty. If the value has no ``@``, only its first
        character stays visible.
    """
    if not email:
        return ""
    local, at, domain = email.partition("@")
    masked_local = (local[:1] + mask_char * 4) if local else mask_char * 4
    return f"{masked_local}{at}{domain}"


def mask_identifier(value: Optional[str], visible: int = 6, mask_char: str = "*") -> str:
    """
    Mask all but the last characters of an identifier for logging.

    Use this function for values that grant access or identify a person, such as the session key of a chat. The visible
    characters allow related log messages to be matched.

    .. code-block:: python

        mask_identifier("77846410f51045319bd666642e325c05")  # "****325c05"

    :param value: The identifier.
    :param visible: The number of characters at the end that stay visible.
    :param mask_char: The character that replaces the others.
    :returns: The masked identifier, or an empty string if ``value`` is empty. A value that isn't longer than
        ``visible`` is masked entirely.
    """
    if not value:
        return ""
    value = str(value)
    if len(value) <= visible:
        return mask_char * 4
    return mask_char * 4 + value[-visible:]


def mask_url_query(url: Optional[str]) -> str:
    """
    Mask the values of the sensitive query parameters of a url for logging.

    The sensitive parameters are :data:`SENSITIVE_QUERY_PARAMETERS`, e.g. the session key of a chat, which grants access
    to the conversation. A url that has none of them is returned unchanged, without re-encoding its query string.

    .. code-block:: python

        mask_url_query("https://example.com/config/?session_key=77846410f51045319bd666642e325c05")
        # "https://example.com/config/?session_key=****325c05"

    :param url: The url, or a path with a query string.
    :returns: The masked url, or an empty string if ``url`` is empty.
    """
    if not url:
        return ""
    url = str(url)
    split_url = urlsplit(url)
    if not split_url.query:
        return url
    parameters = parse_qsl(split_url.query, keep_blank_values=True)
    masked_parameters = []
    found_sensitive_parameter = False
    for name, value in parameters:
        if name in SENSITIVE_QUERY_PARAMETERS:
            value = mask_identifier(value)
            found_sensitive_parameter = True
        masked_parameters.append((name, value))
    if not found_sensitive_parameter:
        return url
    masked_query = urlencode(masked_parameters, safe="*")
    masked_split_url = split_url._replace(query=masked_query)
    masked_url = urlunsplit(masked_split_url)
    return masked_url


@deprecated("Use Pydantic's ``SecretStr`` or other secure alternatives for string masking.")
def mask_string(string: Union[str, bytes], mask_char: str = "*", mask_length: int = 4, string_length: int = 12) -> str:
    """
    Mask all but the last characters of a string.

    .. deprecated:: 0.10.0
        Use Pydantic's ``SecretStr``, or :func:`mask_identifier` for logging.

    .. code-block:: python

        mask_string("supersecretpassword")                                    # "********word"
        mask_string("supersecretpassword", mask_length=3, string_length=8)    # "*****ord"
        mask_string("abc")                                                    # "************"

    :param string: The string, or its UTF-8 bytes. A value of any other type is returned as a string, without masking.
    :param mask_char: The character that replaces the others.
    :param mask_length: The number of characters at the end that stay visible.
    :param string_length: The maximum length of the result.
    :returns: The masked string. A string that is shorter than twice ``mask_length`` is masked entirely.
    :raises ValueError: If ``mask_length`` or ``string_length`` is negative.
    """
    logger.debug("called")
    warnings.warn(
        "mask_string is deprecated and will be removed in a future release.", DeprecationWarning, stacklevel=2
    )
    if isinstance(string, bytes):
        string = string.decode("utf-8")
    if not isinstance(string, str):
        logger.warning("Input is not a string or bytes: %s", type(string))
        return str(string)
    if not string:
        return string
    if mask_length < 0:
        raise ValueError("mask_length must be greater than or equal to 0")
    if string_length < 0:
        raise ValueError("string_length must be greater than or equal to 0")
    if len(string) < 2 * mask_length:
        return mask_char * string_length
    if string_length > len(string):
        string_length = len(string)
    if mask_length > string_length:
        mask_length = string_length

    visible_from = len(string) - mask_length
    masked_string = mask_char * visible_from + string[visible_from:]
    masked_string = masked_string[-string_length:] if len(masked_string) > string_length else masked_string
    return masked_string


def generate_fernet_encryption_key() -> str:
    """
    Generate a Fernet encryption key.

    :returns: The key: 32 random bytes in URL-safe base64.
    """
    logger.debug("Generating new Fernet encryption key.")
    return Fernet.generate_key().decode("utf-8")


@lru_cache(maxsize=LRU_MAXSIZE)
def bool_environment_variable(var_name: str, default: bool) -> bool:
    """
    Return the value of an environment variable as a boolean.

    The result is cached, so later changes to the variable have no effect.

    :param var_name: The name of the variable, with or without its ``SMARTER_`` prefix.
    :param default: The value if the variable isn't set.
    :returns: True if the variable is ``true``, ``1``, ``t``, ``y`` or ``yes``, in upper or lower case.
    """
    logger.debug("called")
    value = os.environ.get(var_name) or os.environ.get(f"{ENVIRONMENT_VARIABLE_PREFIX}{var_name}")
    if value is None:
        return default
    return value.lower() in ["true", "1", "t", "y", "yes"]


__all__ = [
    "is_async_context",
    "hash_factory",
    "bool_environment_variable",
    "generate_fernet_encryption_key",
    "mask_string",
    "mask_url_query",
    "SENSITIVE_QUERY_PARAMETERS",
]
