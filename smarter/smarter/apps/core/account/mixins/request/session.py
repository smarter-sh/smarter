"""The client and its prompt session: the session key, the cache key, and what identifies the client."""

import hashlib
from functools import cached_property
from typing import Optional

from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.exceptions import SmarterValueError
from smarter.common.helpers.url_helpers import session_key_from_url
from smarter.common.utils import hash_factory
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator

from .body import SmarterRequestBodyMixin
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SmarterRequestSessionMixin(SmarterRequestBodyMixin):
    """
    Find the request's prompt session, and identify its client.

    The session key is looked for in the url, the body, a cookie and the GET parameters, in that
    order, and generated when the request carries none.
    """

    @cached_property
    def cache_key(self) -> Optional[str]:
        """
        Returns a cache key for the request.

        This is used to cache the prompt request thread. The key is the sha256 hash of:

        - the class name,
        - the request's user, or ``"Anonymous"``,
        - and the client UID (:attr:`uid`), or ``"unknown_uid"``.

        Currently used by the ApiV1CliPromptConfigApiView and ApiV1CliPromptApiView as a means of sharing the session_key.

        Example::

            request_mixin = SmarterRequestMixin(request)
            key = request_mixin.cache_key
            print(key)  # e.g., 'a1b2c3d4e5f6...'

        :returns: A unique cache key string, or None if there is no request.
        """
        if self._cache_key:
            return self._cache_key

        if not self.smarter_request:
            logger.warning(
                "request is None or not set. Cannot generate cache key.",
            )
            return None

        uid = self.uid or "unknown_uid"
        username = getattr(self.smarter_request, "user", "Anonymous")
        raw_string = f"{self.__class__.__name__}_{str(username)}_cache_key()_{str(uid)}"
        hash_object = hashlib.sha256()
        hash_object.update(raw_string.encode())
        hash_string = hash_object.hexdigest()
        self._cache_key = hash_string

        return self._cache_key

    @property
    def required_cache_key(self) -> str:
        """
        Return :attr:`cache_key`, for code that reads or writes the cache with it.

        :attr:`cache_key` is None only without a request, which a view always has. Rather than read or write
        the cache under the key ``None``, which every such caller would share, this raises.

        :returns: The cache key.
        :raises SmarterValueError: If there is no request, so no cache key.
        """
        key = self.cache_key
        if key is None:
            raise SmarterValueError("There is no request, so no cache key.")
        return key

    @property
    def session_key(self) -> str:
        """
        Getter for the session_key property.

        The session_key is a unique identifier for a prompt session.
        It is used to identify the prompt session across multiple requests.
        If the session_key is not already set, it attempts to find it
        in the request (see :meth:`find_session_key`). Barring that, it generates a new one.

        Example::

            request_mixin = SmarterRequestMixin(request)
            session_key = request_mixin.session_key
            print(session_key)  # e.g., '38486326c21ef4bcb7e7bc305bdb062f16ee97ed8d2462dedb4565c860cd8ecc'

        :returns: The session key as a string.
        """
        if not self._session_key:
            session_key = self.find_session_key()
            if not session_key:
                session_key = self.generate_session_key()
            self._session_key = session_key
            SmarterValidator.validate_session_key(self._session_key)
        return self._session_key

    @property
    def unique_client_string(self) -> str:
        """
        Generate a unique string based on several request attributes.

        This string is used for generating ``session_key`` and ``client_key``.

        The unique string is composed of:

        - Account number, when there is an account
        - URL
        - User agent
        - IP address

        Example::

            request_mixin = SmarterRequestMixin(request)
            unique_str = request_mixin.unique_client_string
            print(unique_str)

        :returns: A unique string representing the client and request context.
        """
        if not self.account:
            return f"{self.url}{self.user_agent}{self.ip_address}"
        return f"{self.account.account_number}{self.url}{self.user_agent}{self.ip_address}"

    @cached_property
    def ip_address(self) -> Optional[str]:
        """
        Get the client's IP address from the request object.

        This property attempts to extract the IP address from the request's META dictionary,
        using the ``REMOTE_ADDR`` key.

        Example::

            request_mixin = SmarterRequestMixin(request)
            ip = request_mixin.ip_address
            print(ip)  # e.g., '192.168.1.100'

        :returns: The client's IP address, the placeholder ``"ip_address"`` if ``REMOTE_ADDR`` is
            missing or empty, or None if the request has no META dictionary.
        """
        if (
            self.smarter_request is not None
            and hasattr(self.smarter_request, "META")
            and isinstance(self.smarter_request.META, dict)
        ):
            return self.smarter_request.META.get("REMOTE_ADDR", "") or "ip_address"
        return None

    @property
    def user_agent(self) -> Optional[str]:
        """
        Get the client's user agent string from the request object.

        This property attempts to extract the user agent from the request's META dictionary,
        using the ``HTTP_USER_AGENT`` key.

        Example::

            request_mixin = SmarterRequestMixin(request)
            ua = request_mixin.user_agent
            print(ua)  # e.g., 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)...'

        :returns: The client's user agent string, the placeholder ``"user_agent"`` if the header is
            missing, or None if the request has no META dictionary.
        """
        if (
            self.smarter_request is not None
            and hasattr(self.smarter_request, "META")
            and isinstance(self.smarter_request.META, dict)
        ):
            # META is a dictionary-like object containing all HTTP headers
            # and other request metadata.
            # HTTP_USER_AGENT is the standard header for user agent information.
            # If it doesn't exist, we return a default value.
            # This is useful for debugging and logging purposes.
            return self.smarter_request.META.get("HTTP_USER_AGENT", "user_agent")
        return None

    def get_cookie_value(self, cookie_name: str) -> Optional[str]:
        """
        Retrieve the value of a cookie from the request object.

        :param cookie_name: Name of the cookie to retrieve.
        :returns: Value of the cookie, or None if there is no request or the cookie does not exist.
        """
        if self.smarter_request and self.smarter_request.COOKIES:
            return self.smarter_request.COOKIES.get(cookie_name)
        return None

    def generate_session_key(self) -> str:
        """
        Generate a new, random session_key.

        :returns: A random 64 character session key.
        """
        session_key = hash_factory(length=64)
        return session_key

    def accepted_session_key(self, session_key: Optional[str], source: str) -> Optional[str]:
        """
        Return a session key that the request carries, if it is well formed.

        The key comes from the client: the url, the request body, a cookie or a get() parameter.
        A malformed key, e.g. a cookie of the same name that another application set on a parent
        domain, is ignored rather than raised, so that the request starts a new session instead
        of failing.

        :param session_key: The raw value that the request carries, or None.
        :param source: Where the value came from, for the log, e.g. ``"cookie"``.
        :returns: The session key, stripped of whitespace and of a trailing slash, or None if
            the value is missing or malformed.
        """
        if not isinstance(session_key, str):
            return None
        session_key = session_key.strip().rstrip("/")
        if not session_key:
            return None
        if not SmarterValidator.is_valid_session_key(session_key):
            logger.warning(
                "ignoring a malformed session key from the %s of the request.",
                source,
            )
            return None
        return session_key

    def find_session_key(self) -> Optional[str]:
        """
        Return the unique prompt session key value for this request.

        The session_key is managed by the /config/ endpoint for the llmclient. The React app calls this endpoint at app initialization to get a JSON dict that includes, among other info, this session_key, which uniquely identifies the device and the individual llmclient session for the device.

        For subsequent prompt requests, the session_key is intended to be sent in the body of the request as a key-value pair, e.g. ``{"session_key": "1234567890"}``.

        The session key is looked for in these places, in this order, and the first well formed
        one (see :meth:`accepted_session_key`) is returned:

        - The URL, e.g. ``http://localhost:9357/workbench/example/config/?session_key=1aeee4c1f183354247f43f80261573da921b0167c7c843b28afd3cb5ebba0d9a``
        - The request body: ``{'session_key': '1aeee4c1f183354247f43f80261573da921b0167c7c843b28afd3cb5ebba0d9a'}``
        - A cookie
        - The request's GET parameters

        :returns: The session key as a string, or None if not found.
        """
        if self._session_key:
            return self._session_key

        session_key: Optional[str]

        # this is our expected case. we look for the session key in the parsed url.
        url_session_key = None
        if self.url:
            url_session_key = session_key_from_url(self.url)
        session_key = self.accepted_session_key(url_session_key, "url")
        if session_key:
            return session_key

        # next, we look for it in the request body data.
        if isinstance(self.data, dict):
            session_key = self.accepted_session_key(self.data.get(SMARTER_CHAT_SESSION_KEY_NAME), "request body")
            if session_key:
                return session_key

        # next, we look for it in the cookie data.
        session_key = self.accepted_session_key(self.get_cookie_value(SMARTER_CHAT_SESSION_KEY_NAME), "cookie")
        if session_key:
            return session_key

        # finally, we look for it in the GET parameters.
        get_session_key = None
        if self.smarter_request:
            get_session_key = self.smarter_request.GET.get(SMARTER_CHAT_SESSION_KEY_NAME)
        session_key = self.accepted_session_key(get_session_key, "get() parameters")
        if session_key:
            return session_key

        return None
