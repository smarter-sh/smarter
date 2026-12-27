"""Helpers for urls."""

from typing import Optional, Union
from urllib.parse import ParseResult, parse_qs, urlparse

from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.lib.django.validators import SmarterValidator


def clean_url(url: str) -> str:
    """
    Remove the query string from a url.

    :param url: The url.
    :returns: The url without its query string.
    """
    parsed_url = urlparse(url)
    retval = parsed_url._replace(query="").geturl()
    return retval


def session_key_from_url(url: Union[str, ParseResult]) -> Optional[str]:
    """
    Return the session key in a url's query string.

    :param url: The url.
    :returns: The session key, or None if the url is empty or has no session key.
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
