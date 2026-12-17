"""
The rate limits of the MCPServer's endpoints.

Each request counts against exactly one bucket, the first of these that applies:

- :attr:`BucketKind.KEY`: a request with a valid api key, to the staff-only endpoint.
- :attr:`BucketKind.USER`: a request that this platform signed for the user who is chatting with
  an LLMClient, from one of its own MCPClients: see :mod:`~smarter.apps.mcpserver.services.acting_user`.
- :attr:`BucketKind.PLATFORM`: a request that this platform signed for nobody in particular, e.g.
  the hourly refresh of its MCPClients' catalogs. They all share one bucket.
- :attr:`BucketKind.ADDRESS`: any other request, by its client's public IP address.
- :attr:`BucketKind.UNKNOWN`: any other request whose public address can't be determined. They
  all share one bucket.

So an authenticated client never uses up its address's budget, and many clients behind one
address, such as the platform's own MCPClients behind its egress addresses, don't share one. A
GitHub token, which the public endpoint accepts, doesn't make a bucket: Smarter can't check it
without calling GitHub, so a client could send a new random token with every request.

Each bucket has two limits a minute, its *policies*:

- :data:`REQUESTS_POLICY`: every request. ``smarter_settings.app_mcpserver_rate_limit`` for an
  address, ``app_mcpserver_rate_limit_key`` for a key, a user or the platform, and
  ``app_mcpserver_rate_limit_unknown`` for the unknown addresses.
- :data:`TOOL_CALLS_POLICY`: each ``tools/call`` message, which costs far more than ``tools/list``
  or ``ping``. ``smarter_settings.app_mcpserver_rate_limit_tool_calls`` for every bucket.

The counts are kept in fixed one-minute windows, in Redis, so that every pod of the platform shares
them. A request beyond either limit is answered ``429 Too Many Requests``, with a ``Retry-After``
header, until the window ends. Every response that a bucket counted carries the IETF RateLimit
header fields (draft-ietf-httpapi-ratelimit-headers), :meth:`RateLimitState.headers`, so that a
client can slow down before it is refused. They carry no partition key: nothing that identifies
the client is sent back.

A bucket's cache key holds an HMAC of its identity, made with the platform's ``SECRET_KEY``, never
the address or the key itself, and neither is ever logged.

The client's address is found as :class:`~smarter.common.mixins.SmarterMiddlewareMixin`
finds it, from ``X-Forwarded-For``, ``X-Real-IP``, ``CF-Connecting-IP`` or the connection
itself, ignoring private addresses, which are the platform's own proxies.

.. note::

    **Experimental.** The MCPServer was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import time
from dataclasses import dataclass
from enum import Enum
from typing import Final, Optional, get_args, get_type_hints

import mcp_types
from cache_results import lazy_cache
from django.http import HttpRequest
from django.utils.crypto import salted_hmac
from pydantic import JsonValue

from smarter.apps.mcpserver.services.acting_user import ActingUser
from smarter.common.conf import smarter_settings
from smarter.common.mixins import SmarterMiddlewareMixin

WINDOW_SECONDS = 60
"""The length of a rate limit window, in seconds."""

WINDOW_KEY_TIMEOUT = WINDOW_SECONDS * 2
"""How long a window's count is kept in the cache: two windows, so that it outlives its window."""

RATE_LIMITED = -32010
"""The JSON-RPC error code of a rate-limited request, in the implementation-defined range of MCP's error codes."""

REQUESTS_POLICY = "requests"
"""The name of the policy that counts every request, in the RateLimit header fields."""

TOOL_CALLS_POLICY = "tool-calls"
"""The name of the policy that counts ``tools/call`` messages, in the RateLimit header fields."""

RATELIMIT_POLICY_HEADER = "RateLimit-Policy"
"""The header field of a bucket's policies: each one's quota and window."""

RATELIMIT_HEADER = "RateLimit"
"""The header field of a bucket's current state: each policy's available quota, and the seconds until it resets."""


def _method_of(request_type: type) -> str:
    """
    Return the JSON-RPC method of an MCP request type, from the ``Literal`` of its ``method`` field.

    :param request_type: An MCP request model, e.g. ``mcp_types.CallToolRequest``.
    :returns: Its method, e.g. ``tools/call``.
    """
    hints = get_type_hints(request_type)
    (method,) = get_args(hints["method"])
    return method


TOOLS_CALL_METHOD: Final[str] = _method_of(mcp_types.CallToolRequest)
"""The JSON-RPC method of a tool call, ``tools/call``, read from the MCP types' ``CallToolRequest``."""

BUCKET_SALT = "smarter.apps.mcpserver.protocol.ratelimit.bucket"
"""The salt of a bucket's HMAC, so that it matches no other value that the platform hashes with ``SECRET_KEY``."""

DIGEST_LENGTH = 32
"""The hex digits of a bucket's HMAC that its cache keys keep: 128 bits."""


class BucketKind(str, Enum):
    """What a rate limit bucket counts: see the module's docstring."""

    KEY = "key"
    USER = "user"
    PLATFORM = "platform"
    ADDRESS = "address"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Bucket:
    """
    The client that a request counts against.

    :param kind: What it counts.
    :param identity: The api key, user id or address, or "" for the platform and the unknown
        addresses. It is never logged, nor stored: the cache keys hold its :meth:`digest`.
    """

    kind: BucketKind
    identity: str = ""

    def __repr__(self) -> str:
        """Return the bucket's kind only, so that its identity is never logged by accident."""
        return f"Bucket({self.kind.value})"

    def digest(self) -> str:
        """
        Return an HMAC of the bucket's kind and identity, made with the platform's ``SECRET_KEY`` and.

        :data:`BUCKET_SALT`, by :func:`django.utils.crypto.salted_hmac`, as the login audit does.

        Unlike a plain hash, it can't be reversed by hashing every IPv4 address.

        :returns: :data:`DIGEST_LENGTH` hex digits.
        """
        message = f"{self.kind.value}:{self.identity}"
        mac = salted_hmac(BUCKET_SALT, message, algorithm="sha256")
        full_digest = mac.hexdigest()
        return full_digest[:DIGEST_LENGTH]

    def request_limit(self) -> int:
        """
        Return the bucket's limit of requests a minute, from the platform's settings.

        :returns: The limit, or 0 if it is off.
        """
        if self.kind == BucketKind.ADDRESS:
            return smarter_settings.app_mcpserver_rate_limit
        if self.kind == BucketKind.UNKNOWN:
            return smarter_settings.app_mcpserver_rate_limit_unknown
        return smarter_settings.app_mcpserver_rate_limit_key

    def tool_call_limit(self) -> int:
        """
        Return the bucket's limit of ``tools/call`` messages a minute, from the platform's settings.

        :returns: The limit, or 0 if it is off.
        """
        return smarter_settings.app_mcpserver_rate_limit_tool_calls


@dataclass(frozen=True)
class PolicyState:
    """
    One policy of a bucket, in the current window.

    :param name: :data:`REQUESTS_POLICY` or :data:`TOOL_CALLS_POLICY`.
    :param limit: Its limit in a window, or 0 if it is off.
    :param count: What the bucket has used of it in the current window, this request included.
    """

    name: str
    limit: int
    count: int

    @property
    def is_on(self) -> bool:
        """Whether the policy limits anything: a limit of 0 turns it off."""
        return self.limit > 0

    @property
    def is_over(self) -> bool:
        """Whether the bucket has used more than the limit."""
        if not self.is_on:
            return False
        return self.count > self.limit

    @property
    def available(self) -> int:
        """What is left of the limit in the current window, at least 0."""
        left = self.limit - self.count
        return max(0, left)


@dataclass(frozen=True)
class RateLimitState:
    """
    A bucket's two policies after a request was counted, and the seconds left in the window.

    :param bucket: The bucket.
    :param requests: Its :data:`REQUESTS_POLICY`.
    :param tool_calls: Its :data:`TOOL_CALLS_POLICY`.
    :param seconds_left: The seconds until the window ends, at least 1.
    :param calls_tools: Whether this request has ``tools/call`` messages.
    """

    bucket: Bucket
    requests: PolicyState
    tool_calls: PolicyState
    seconds_left: int
    calls_tools: bool = False

    @property
    def is_over(self) -> bool:
        """
        Whether the request must be refused.

        It is over the request limit, or it calls tools and the bucket is over the tool call limit.
        A client that has used up its tool calls may still list the tools and ping.
        """
        if self.requests.is_over:
            return True
        if not self.calls_tools:
            return False
        return self.tool_calls.is_over

    def policies(self) -> list[PolicyState]:
        """
        Return the policies that are on, in the order the header fields list them.

        :returns: The policies whose limit isn't 0.
        """
        policies = []
        for policy in (self.requests, self.tool_calls):
            if policy.is_on:
                policies.append(policy)
        return policies

    def headers(self) -> dict[str, str]:
        """
        Return the IETF RateLimit header fields of the bucket.

        ``RateLimit-Policy`` lists each policy's quota ``q`` and window ``w``, and ``RateLimit``
        its available quota ``a`` and the seconds ``w`` until it resets, e.g.::

            RateLimit-Policy: "requests";q=1200;w=60, "tool-calls";q=120;w=60
            RateLimit: "requests";a=1134;w=27, "tool-calls";a=118;w=27

        :returns: The two fields, or no field if both policies are off.
        """
        policy_items = []
        state_items = []
        for policy in self.policies():
            policy_items.append(f'"{policy.name}";q={policy.limit};w={WINDOW_SECONDS}')
            state_items.append(f'"{policy.name}";a={policy.available};w={self.seconds_left}')
        if not policy_items:
            return {}
        headers = {
            RATELIMIT_POLICY_HEADER: ", ".join(policy_items),
            RATELIMIT_HEADER: ", ".join(state_items),
        }
        return headers

    def refusal_message(self) -> str:
        """
        Return the message of a refused request's JSON-RPC error: which limit it is over.

        :returns: The message.
        """
        if self.requests.is_over:
            return "rate limit exceeded: too many requests. Try again later."
        return "rate limit exceeded: too many tool calls. Try again later."


class ClientAddress(SmarterMiddlewareMixin):
    """
    Finds a request's client address, as the platform's middleware does, outside of a middleware.

    :class:`~smarter.common.mixins.SmarterMiddlewareMixin` knows which headers carry the
    client's address behind the platform's proxies, in
    :meth:`~smarter.common.mixins.SmarterMiddlewareMixin.get_client_ip`. It is a middleware, so
    its constructor needs a ``get_response`` callable, which is never called here.
    """

    def __init__(self):
        """Create the helper, with a ``get_response`` that is never called."""
        super().__init__(get_response=lambda request: None)


_client_address: Optional[ClientAddress] = None
"""The one :class:`ClientAddress` of the process, created on the first call of :func:`client_ip`."""


def client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return the public IP address of a request's client.

    The :class:`ClientAddress` helper is created on the first call, and reused.

    :param request: The request.
    :returns: The address, or None if it cannot be determined.
    """
    global _client_address  # pylint: disable=global-statement
    if _client_address is None:
        _client_address = ClientAddress()
    return _client_address.get_client_ip(request)


def address_bucket(request: HttpRequest) -> Bucket:
    """
    Return the bucket of a request without a credential: its client's address, or the unknown addresses.

    :param request: The request.
    :returns: An :attr:`BucketKind.ADDRESS` bucket, or the one :attr:`BucketKind.UNKNOWN` bucket.
    """
    ip = client_ip(request)
    if ip is None:
        return Bucket(BucketKind.UNKNOWN)
    return Bucket(BucketKind.ADDRESS, ip)


def key_bucket(key: str) -> Bucket:
    """
    Return the bucket of a valid api key.

    :param key: The key, which only the bucket's HMAC keeps.
    :returns: A :attr:`BucketKind.KEY` bucket.
    """
    return Bucket(BucketKind.KEY, key)


def acting_user_bucket(verified: ActingUser) -> Bucket:
    """
    Return the bucket of a request that this platform signed.

    :param verified: The verified acting user.
    :returns: A :attr:`BucketKind.USER` bucket for a user, or the one :attr:`BucketKind.PLATFORM`
        bucket for nobody in particular.
    """
    if verified.user_id is None:
        return Bucket(BucketKind.PLATFORM)
    return Bucket(BucketKind.USER, str(verified.user_id))


def tool_calls_in(payload: JsonValue) -> int:
    """
    Return the number of ``tools/call`` messages in a request's JSON-RPC message, or batch.

    :param payload: The request's body, parsed.
    :returns: The number of messages whose method is :data:`TOOLS_CALL_METHOD`.
    """
    if isinstance(payload, list):
        messages = payload
    else:
        messages = [payload]
    count = 0
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("method") == TOOLS_CALL_METHOD:
            count += 1
    return count


def current_window() -> int:
    """
    Return the number of the current rate limit window.

    The windows are numbered from the Unix epoch, so every pod agrees on the current one.

    :returns: The number of :data:`WINDOW_SECONDS`-long windows since the epoch.
    """
    now = time.time()
    return int(now // WINDOW_SECONDS)


def retry_after() -> int:
    """
    Return the seconds until the current rate limit window ends, for a ``Retry-After`` header.

    :returns: The seconds left in the window, at least 1.
    """
    now = time.time()
    seconds_into_window = int(now % WINDOW_SECONDS)
    seconds_left = WINDOW_SECONDS - seconds_into_window
    return max(1, seconds_left)


def rate_limit_key(policy: str, bucket: Bucket, window: int) -> str:
    """
    Return the cache key of a bucket's count of a policy in a window.

    :param policy: :data:`REQUESTS_POLICY` or :data:`TOOL_CALLS_POLICY`.
    :param bucket: The bucket.
    :param window: The window's number, from :func:`current_window`.
    :returns: The key, e.g. ``smarter.apps.mcpserver.protocol.ratelimit.requests.address.<hmac>.29374512``.
    """
    return f"smarter.apps.mcpserver.protocol.ratelimit.{policy}.{bucket.kind.value}.{bucket.digest()}.{window}"


def increment(key: str, amount: int) -> int:
    """
    Add to a count in the cache, and return the new count.

    The first increment of a window creates its key with ``add()``, and each later one uses
    ``incr()``, which is atomic, so that concurrent requests on every pod are all counted.

    :param key: The count's key, from :func:`rate_limit_key`.
    :param amount: What to add, at least 1.
    :returns: The count, this amount included.
    """
    is_first = lazy_cache.add(key, amount, timeout=WINDOW_KEY_TIMEOUT)
    if is_first:
        return amount
    try:
        count = lazy_cache.incr(key, amount)
    except ValueError:
        # the key expired between add() and incr().
        lazy_cache.set(key, amount, timeout=WINDOW_KEY_TIMEOUT)
        count = amount
    return count


def current_count(key: str) -> int:
    """
    Return a count in the cache, without changing it.

    :param key: The count's key, from :func:`rate_limit_key`.
    :returns: The count, or 0 if the window has none yet.
    """
    count = lazy_cache.get(key)
    if count is None:
        return 0
    return int(count)


def consume(bucket: Bucket, tool_calls: int = 0) -> RateLimitState:
    """
    Count a request, and its tool calls, against a bucket.

    A request that is refused counts too, so that a client that keeps sending is refused until the
    window ends.

    Side effects: up to two cache writes, one for each policy that is on, and a read of the tool
    calls' count for a request without any.

    :param bucket: The bucket.
    :param tool_calls: The request's ``tools/call`` messages, from :func:`tool_calls_in`.
    :returns: The bucket's state, this request included.
    """
    window = current_window()
    request_limit = bucket.request_limit()
    request_count = 0
    if request_limit:
        request_count = increment(rate_limit_key(REQUESTS_POLICY, bucket, window), 1)
    tool_call_limit = bucket.tool_call_limit()
    tool_call_count = 0
    if tool_call_limit:
        tool_calls_key = rate_limit_key(TOOL_CALLS_POLICY, bucket, window)
        if tool_calls:
            tool_call_count = increment(tool_calls_key, tool_calls)
        else:
            tool_call_count = current_count(tool_calls_key)
    state = RateLimitState(
        bucket=bucket,
        requests=PolicyState(REQUESTS_POLICY, request_limit, request_count),
        tool_calls=PolicyState(TOOL_CALLS_POLICY, tool_call_limit, tool_call_count),
        seconds_left=retry_after(),
        calls_tools=tool_calls > 0,
    )
    return state


__all__ = [
    "RATE_LIMITED",
    "Bucket",
    "BucketKind",
    "RateLimitState",
    "acting_user_bucket",
    "address_bucket",
    "client_ip",
    "consume",
    "key_bucket",
    "retry_after",
    "tool_calls_in",
]
