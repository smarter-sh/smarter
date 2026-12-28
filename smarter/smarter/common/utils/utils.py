"""
Functions for sensitive values, random strings and environment variables.

**Masking for the log.** The web console displays the log to users, so it must not contain credentials or personal data.
Mask such a value before you log it:

- :func:`mask_email` for an email address or username.
- :func:`mask_identifier` for a key or token.
- :func:`mask_url_query` for a url that may contain the session key of a chat.

**Generating values.** :func:`generate_fernet_encryption_key` creates a key for encryption. :func:`hash_factory` creates
a random string, which isn't suitable for security purposes.

**Inspecting the process.** :func:`bool_environment_variable` reads an environment variable before the platform's
settings are loaded. Afterwards, use ``smarter_settings``. :func:`is_async_context` determines whether an event loop is
running.
"""

import asyncio
import hashlib
import os
import random
import re
import warnings
from functools import lru_cache
from typing import Any, Optional, Union
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from warnings import deprecated

from cryptography.fernet import Fernet

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

LRU_MAXSIZE = 128
"""The number of environment variables whose values :func:`bool_environment_variable` caches."""

SENSITIVE_QUERY_PARAMETERS: tuple[str, ...] = ("session_key",)
"""The query parameters that grant access to something, whose values :func:`mask_url_query` therefore masks."""


ENVIRONMENT_VARIABLE_PREFIX = "SMARTER_"
"""
The prefix of Smarter's environment variables, e.g. ``SMARTER_PLATFORM_ROOT_DOMAIN``.

It distinguishes them from the variables of other software in the same container. The prefix is the same on every
platform, including those with a different name in ``SMARTER_PLATFORM_BRANDING_APP_NAME``.
"""


def is_async_context():
    """
    Return whether the calling code runs in an asyncio event loop.

    Django doesn't permit synchronous database access there, and raises ``SynchronousOnlyOperation``. Code that can be
    called from both synchronous and asynchronous code uses this function to avoid it.

    :returns: True if the current thread is running an event loop.
    """
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def hash_factory(length: int = 16) -> str:
    """
    Return a random hexadecimal string.

    It is intended for identifiers that must be unique, such as the key of a journal entry or the names of resources in
    the unit tests.

    .. warning::

        The string is predictable, because it is based on Python's :mod:`random` module. Use :mod:`secrets` for
        passwords, tokens and any other value that must not be guessed.

    :param length: The number of characters, up to 64. A short string is less likely to be unique.
    :returns: The string, e.g. ``a3f9c1e2b4d5f6a7``.
    """
    return hashlib.sha256(str(random.getrandbits(256)).encode("utf-8")).hexdigest()[:length]


def mask_email(email: Optional[str], mask_char: str = "*") -> str:
    """
    Mask an email address or username, so that it can be logged.

    The first character and the domain stay visible, which is usually sufficient to distinguish accounts in the log. The
    length of the result doesn't reveal that of the address.

    .. code-block:: python

        mask_email("jane.doe@example.com")  # "j****@example.com"
        mask_email("jane")                  # "j****"

    :param email: The email address. A username without ``@`` is also accepted.
    :param mask_char: The character that replaces the others.
    :returns: The masked address, or an empty string if ``email`` is empty.
    """
    if not email:
        return ""
    local, at, domain = email.partition("@")
    masked_local = (local[:1] + mask_char * 4) if local else mask_char * 4
    return f"{masked_local}{at}{domain}"


def mask_identifier(value: Optional[str], visible: int = 6, mask_char: str = "*") -> str:
    """
    Mask an identifier, so that it can be logged.

    Use this function for a value that grants access to something, such as an api key, or that identifies a person. The
    last characters stay visible, so that log messages that concern the same identifier can be matched. The length of
    the result doesn't reveal that of the identifier.

    .. code-block:: python

        mask_identifier("77846410f51045319bd666642e325c05")             # "****325c05"
        mask_identifier("77846410f51045319bd666642e325c05", visible=2)  # "****05"

    :param value: The identifier.
    :param visible: The number of characters at the end that stay visible.
    :param mask_char: The character that replaces the others.
    :returns: The masked identifier, or an empty string if ``value`` is empty. An identifier with no more than
        ``visible`` characters is masked completely.
    """
    if not value:
        return ""
    value = str(value)
    if len(value) <= visible:
        return mask_char * 4
    return mask_char * 4 + value[-visible:]


def mask_url_query(url: Optional[str]) -> str:
    """
    Mask the sensitive parameters in a url, so that it can be logged.

    The parameters are those in :data:`SENSITIVE_QUERY_PARAMETERS`. For example, anyone who knows the session key of a
    chat can read the conversation.

    .. code-block:: python

        mask_url_query("https://example.com/config/?session_key=77846410f51045319bd666642e325c05")
        # "https://example.com/config/?session_key=****325c05"

    :param url: The url, or only its path and query string.
    :returns: The masked url, or an empty string if ``url`` is empty. A url without a sensitive parameter is returned
        unchanged.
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


URL_PATTERN = re.compile(r"(https?://)(?:[^/?#\s]*@)?([^/?#\s]+)[/?#]\S*", re.IGNORECASE)
"""
Matches a url that has more than a host, in three parts.

- ``(https?://)``: the scheme, which is kept;
- ``(?:[^/?#\\s]*@)?``: a username and password, if any;
- ``([^/?#\\s]+)``: the host and port, which are kept;
- ``[/?#]\\S*``: the path, query and fragment, up to the next space.
"""

QUOTED_PATTERN = re.compile(r"'.*'", re.DOTALL)
"""Matches everything from the first single quote of a text to its last, because a quoted value can hold a quote."""


def mask_url_paths(text: Any) -> str:
    """
    Shorten each url in a text to its host, for a log entry.

    A url's path and query can hold what a person asked for, or a credential.

    .. code-block:: python

        mask_url_paths("https://example.com/people/jane?token=abc could not be read: HTTP 404.")
        # 'https://example.com/... could not be read: HTTP 404.'

    :param text: The text, e.g. a url, or an error message that quotes one.
    :returns: The text, with ``/...`` in place of the rest of each url.
    """
    return URL_PATTERN.sub(r"\1\2/...", str(text))


def mask_quoted_values(error: Any) -> str:
    """
    Remove the values that a database's error message quotes, for a log entry.

    .. code-block:: python

        mask_quoted_values("(1062, \"Duplicate entry 'jane@example.com' for key 'email'\")")
        # '(1062, "Duplicate entry \'...\'")'

    :param error: The error message.
    :returns: The message, with ``'...'`` in place of everything from its first single quote to its last.
    """
    return QUOTED_PATTERN.sub("'...'", str(error))


@deprecated("Use Pydantic's ``SecretStr`` or other secure alternatives for string masking.")
def mask_string(string: Union[str, bytes], mask_char: str = "*", mask_length: int = 4, string_length: int = 12) -> str:
    """
    Mask a string, except for its last characters.

    .. deprecated:: 0.10.0
        Use :func:`mask_identifier` to log a value, and Pydantic's ``SecretStr`` to store one.

    Unlike :func:`mask_identifier`, the result has up to ``string_length`` characters, and can therefore reveal the
    length of a short string.

    .. code-block:: python

        mask_string("supersecretpassword")                                  # "********word"
        mask_string("supersecretpassword", mask_length=3, string_length=8)  # "*****ord"
        mask_string("abc")                                                  # "************"

    :param string: The string, or its UTF-8 bytes. A value of any other type is converted to a string and is **not**
        masked.
    :param mask_char: The character that replaces the others.
    :param mask_length: The number of characters at the end that stay visible, despite its name.
    :param string_length: The maximum length of the result.
    :returns: The masked string. A string that is shorter than twice ``mask_length`` is masked completely.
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
    Generate a key for symmetric encryption with :class:`cryptography.fernet.Fernet`.

    Smarter encrypts the values of Secrets, and the tool calls that it sends to workers, with such keys. Data can be
    decrypted only with the key that encrypted it, so a generated key must be stored if the data is to be read again.

    :returns: The key: 32 bytes from a cryptographically secure source, in URL-safe base64.
    """
    logger.debug("Generating new Fernet encryption key.")
    return Fernet.generate_key().decode("utf-8")


@lru_cache(maxsize=LRU_MAXSIZE)
def bool_environment_variable(var_name: str, default: bool) -> bool:
    """
    Read an environment variable that turns something on or off.

    Use this function only in code that runs before the platform's settings are loaded. Elsewhere, add a field to
    ``smarter_settings``, which validates and documents it.

    The value is cached for the lifetime of the process, so a later change to the variable has no effect.

    :param var_name: The name of the variable. The prefix ``SMARTER_`` can be omitted.
    :param default: The result if the variable isn't set.
    :returns: True if the value is ``true``, ``1``, ``t``, ``y`` or ``yes``, regardless of case. Any other value is
        False.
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
