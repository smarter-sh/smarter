"""
Extraction of the session key from the url of an LLMClient.

The url of a page or of the chat api can identify a conversation with the ``session_key`` parameter of its query string.
The functions in this module read the parameter, and remove it to obtain the url of the LLMClient itself.
"""

from typing import Optional, Union
from urllib.parse import ParseResult, parse_qs, urlparse

from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.lib.django.validators import SmarterValidator


def clean_url(url: str) -> str:
    """
    Remove the query string from a url.

    The views of the prompt workbench use it to build the url of an LLMClient from the url of the request, whose query
    string contains the session key.

    .. code-block:: python

        clean_url("https://example.com/chat/?session_key=abc")  # "https://example.com/chat/"

    :param url: The url.
    :returns: The url without its query string. A fragment such as ``#top`` remains.
    """
    parsed_url = urlparse(url)
    retval = parsed_url._replace(query="").geturl()
    return retval


def session_key_from_url(url: Union[str, ParseResult]) -> Optional[str]:
    """
    Return the value of the ``session_key`` parameter in the query string of a url.

    .. code-block:: python

        session_key_from_url("https://example.com/chat/?session_key=abc")  # "abc"
        session_key_from_url("https://example.com/chat/")  # None

    :param url: The url, or the result of :func:`urllib.parse.urlparse`.
    :returns: The session key without surrounding whitespace, or None if the url is empty or has no such parameter. The
        format of the key isn't verified.
    :raises SmarterValueError: If the url is invalid.
    """
    if not url:
        return None
    if isinstance(url, ParseResult):
        url = url.geturl()
    if isinstance(url, str):
        SmarterValidator.validate_url(url)
        parsed_url = urlparse(url)
        query_params = parse_qs(parsed_url.query)
        session_key = query_params.get(SMARTER_CHAT_SESSION_KEY_NAME, [None])[0]
        session_key = session_key.strip() if isinstance(session_key, str) else None
        return session_key
    return None
