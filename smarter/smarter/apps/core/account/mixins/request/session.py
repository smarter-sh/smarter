"""
The sixth layer of the request mixin: the prompt session that a request continues, and the client that sent it.

A conversation with an LLMClient takes many requests, and HTTP doesn't connect them. Each request therefore carries a
session key, and this layer finds it. The CLI doesn't send one, so its views store the key in the cache, under a cache
key that identifies the client.

**What it provides**

- **The session key**: :attr:`~SmarterRequestSessionMixin.session_key` is the key that the request carries, or a new
  random one.
- **The cache key**: :attr:`~SmarterRequestSessionMixin.cache_key` identifies the client, for a view that stores the
  session key on its behalf.
- **The client**: :attr:`~SmarterRequestSessionMixin.ip_address`, :attr:`~SmarterRequestSessionMixin.user_agent` and
  :attr:`~SmarterRequestSessionMixin.unique_client_string`.

**How it works**

:meth:`~SmarterRequestSessionMixin.find_session_key` looks for the key in the URL, the body, a cookie and the GET
parameters, in that order. For example, Smarter Chat first calls the LLMClient's ``/config/`` endpoint without a key,
and the response contains a new one. Smarter Chat then sends that key in the body of each prompt, and
:attr:`~SmarterRequestSessionMixin.session_key` returns it.

A session key comes from the client, so it is validated. A malformed key is ignored, and the request starts a new
session.
"""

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
    The prompt session of a request, and the identification of its client.

    It is the sixth layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and isn't
    instantiated on its own. Views read :attr:`session_key`. A CLI view, whose client sends no session key, reads
    :attr:`required_cache_key` to look up the session that the client used last.

    The session key is looked for in the URL, the body, a cookie and the GET parameters, in that order, and generated
    when the request carries none. A subclass that needs separate sessions, e.g. for each LLMClient, extends
    :meth:`cache_key_parts`.
    """

    cache_key_namespace = "smarter_prompt_session"
    """The first part of every :attr:`cache_key`, which keeps these keys apart from the cache's other keys."""

    def cache_key_parts(self) -> list[str]:
        """
        Return the values that identify the cached prompt session of this request's client.

        The parts are, in order:

        - :attr:`cache_key_namespace`,
        - ``user=<id>``: the id of the request's user, or ``user=anonymous``,
        - ``uid=<uid>``: the client's UID (:attr:`uid`), or ``uid=unknown_uid``.

        The user's id never changes, as a username may. The class name of the view is deliberately
        not a part, so that every view that serves the same client finds the same key. A view adds
        what else tells sessions apart, such as the LLMClient's name.

        :returns: The parts, as strings.
        """
        user = getattr(self.smarter_request, "user", None)
        user_id = getattr(user, "pk", None)
        if user_id is None:
            user_part = "user=anonymous"
        else:
            user_part = f"user={user_id}"

        uid = self.uid or "unknown_uid"
        uid_part = f"uid={uid}"

        return [self.cache_key_namespace, user_part, uid_part]

    @cached_property
    def cache_key(self) -> Optional[str]:
        """
        Return the cache key for the request's prompt session.

        The key is the sha256 hash of :meth:`cache_key_parts`, joined by ``|``. ApiV1CliPromptConfigApiView
        and ApiV1CliPromptApiView cache the session key under it, so that a client's later prompts, to
        either view, continue the same session.

        :returns: The key, 64 hexadecimal characters, or None if there is no request.
        """
        if self._cache_key:
            return self._cache_key

        if not self.smarter_request:
            logger.warning(
                "request is None or not set. Cannot generate cache key.",
            )
            return None

        parts = self.cache_key_parts()
        raw_string = "|".join(parts)
        self._cache_key = hashlib.sha256(raw_string.encode()).hexdigest()

        return self._cache_key

    @property
    def required_cache_key(self) -> str:
        """
        Return :attr:`cache_key`, for code that reads or writes the cache with it.

        :attr:`cache_key` is None only without a request, which a view always has. This property raises instead of
        returning None, because all callers without a request would otherwise share the cache entry of the key ``None``.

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
        Return the key of the request's prompt session, which stays the same across the requests of a conversation.

        It is the key that was passed to the constructor, or else the one that the request carries
        (:meth:`find_session_key`), or else a new one.

        :returns: The session key, 64 characters long.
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
        Return a string that describes the client and the URL of the request, for diagnostics.

        It joins the account number, when there is an account, with the URL, the user agent and the IP address.
        ``to_json()`` reports it. The session key isn't derived from it: :meth:`generate_session_key` is random.

        :returns: The string. Clients that share an IP address and a browser version can have the same one.
        """
        if not self.account:
            return f"{self.url}{self.user_agent}{self.ip_address}"
        return f"{self.account.account_number}{self.url}{self.user_agent}{self.ip_address}"

    @cached_property
    def ip_address(self) -> Optional[str]:
        """
        Return the address that the request came from, ``REMOTE_ADDR``.

        Behind a proxy, it can be the proxy's address.

        :returns: The IP address, the placeholder ``"ip_address"`` if ``REMOTE_ADDR`` is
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
        Return the client's user agent, from the ``User-Agent`` header.

        :returns: The user agent, the placeholder ``"user_agent"`` if the header is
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
        Return the value of one of the request's cookies.

        :param cookie_name: The cookie's name.
        :returns: The value, or None if there is no request or the cookie does not exist.
        """
        if self.smarter_request and self.smarter_request.COOKIES:
            return self.smarter_request.COOKIES.get(cookie_name)
        return None

    def generate_session_key(self) -> str:
        """
        Generate a new, random session key.

        :returns: The session key, 64 characters long.
        """
        session_key = hash_factory(length=64)
        return session_key

    def accepted_session_key(self, session_key: Optional[str], source: str) -> Optional[str]:
        """
        Return a session key that the request carries, if it is well formed.

        The key comes from the client: the URL, the request body, a cookie or a GET parameter.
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
        Return the session key that the request carries.

        The LLMClient's ``/config/`` endpoint issues the key. Smarter Chat calls this endpoint when it starts, and the
        JSON response contains, among other things, the session key, which identifies the browser's session with that
        one LLMClient. Smarter Chat then sends the key in the body of each prompt request, as ``session_key``.

        The session key is looked for in these places, in this order, and the first well formed
        one (see :meth:`accepted_session_key`) is returned:

        1. The URL, e.g. ``http://localhost:9357/workbench/llm-clients/<hashed_id>/config/?session_key=<key>``
        2. The request body, e.g. ``{"session_key": "<key>"}``
        3. A cookie
        4. The request's GET parameters

        :returns: The session key, or None if the request has no valid one.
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
