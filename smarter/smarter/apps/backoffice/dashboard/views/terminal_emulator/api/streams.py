"""
Mostly GitHub Copilot vibecoded SSE log streaming views for dashboard clients.

This module provides a login-protected Django view,
:func:`stream_user_logs`, that streams server log output to the browser using
Server-Sent Events (SSE).

The view subscribes to a Redis Pub/Sub channel derived from the authenticated
user context and forwards log records to connected clients in SSE format.

Behavior
--------

- Uses the ``default`` Redis connection configured through ``django-redis``.
- Verifies ``smarter_settings.app_dashboard_server_logs_enable`` before opening a
    stream.
- Streams only the records at or above a minimum log level: the ``level``
    query parameter, for example ``?level=DEBUG``, or by default
    ``smarter_settings.log_level``. Smarter Chat's Sandbox mode asks for
    ``DEBUG``, and its Production mode for the default.
- Streams only the records of one request, when the ``request_id`` query
    parameter is set: the records that the request's ``X-Smarter-RequestId``
    header tagged. See
    :class:`smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware`.
    The Prompt Passthrough's Server Logs tab streams the logs of each prompt
    that it sends this way.
- Streams only the records of one chat, when the ``session_key`` query
    parameter is set: the records of the requests to an LLMClient's api with
    that chat session key. The workbench's Console streams the logs of its chat
    this way.
- Emits a retry hint and keepalive comments to keep long-lived connections
    healthy through intermediate proxies.
- Ends the stream when its Redis connection is lost, e.g. when Redis restarts,
    so that the browser reconnects after the retry hint.
- Ends the stream when the server process is told to stop (``SIGTERM`` or
    ``SIGINT``), e.g. when a deploy replaces the pod, so that uvicorn's graceful
    shutdown doesn't wait for it and then cancel it, and the browser reconnects
    to a server that is still running. See :func:`_watch_for_shutdown`.
- Closes the Redis Pub/Sub connection when the stream terminates.

SSE payload format
------------------

- ``retry: 3000`` is sent once when a client first connects.
- Each log line is sent as ``data: <line>`` followed by a blank line.
- ``: keepalive`` comments are sent during idle periods.

See Also
--------

- :mod:`smarter.lib.logging.redis_log_handler`
"""

import asyncio
import json as std_json  # one-line JSON: smarter.lib.json.dumps always indents
import signal
import threading
from http import HTTPStatus
from types import FrameType
from typing import TYPE_CHECKING, Any, AsyncIterator, Iterator, Optional, Union

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, StreamingHttpResponse
from django_redis import get_redis_connection
from redis.exceptions import RedisError

from smarter.apps.core.account.models import get_resolved_user
from smarter.common.conf import smarter_settings
from smarter.common.utils import mask_identifier
from smarter.lib import logging
from smarter.lib.logging.redis_log_handler import (
    build_channel,
    get_user_context,
    job_id_factory,
    stream_key,
    valid_request_id,
    valid_session_key,
)
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from redis import Redis
    from redis.client import PubSub

logger = logging.getSmarterLogger(__name__)
STREAM_REPLAY_BATCH_SIZE = 500
STREAM_REPLAY_MAX_ENTRIES = 2000

STREAM_POLL_SECONDS = 5.0
"""
How long one wait for a live message lasts, in seconds.

After each wait, the stream sends a keepalive when nothing arrived, and ends when the server is
shutting down. It is well below uvicorn's 30 second graceful shutdown
(``--timeout-graceful-shutdown`` in the Helm chart's ``deployment-api.yaml``), so an open stream
never holds a stopping pod until uvicorn cancels it (#1127).
"""

SHUTDOWN_SIGNALS = (signal.SIGTERM, signal.SIGINT)
"""The signals that tell the server process to stop, as uvicorn handles them."""

_shutdown_state = {"watching": False, "shutting_down": False}
"""
Whether :func:`_watch_for_shutdown` has installed its signal handlers in this process, and whether.

one of them has been called since.
"""


def _is_shutting_down() -> bool:
    """
    Return True when the server process has been told to stop.

    :return: True after a :data:`SHUTDOWN_SIGNALS` signal reached this process.
    :rtype: bool
    """
    return _shutdown_state["shutting_down"]


def _chain_shutdown_handler(sig: signal.Signals) -> None:
    """
    Install a handler of one signal that notes the shutdown, then calls the server's own handler.

    The handler is installed only over a handler that the server installed, such as uvicorn's
    ``Server.handle_exit``. When the signal still has its default action (or is ignored), the
    process isn't run by a server that shuts down gracefully, and that action is left alone.

    :param sig: The signal.
    :type sig: signal.Signals
    """
    previous_handler = signal.getsignal(sig)
    if not callable(previous_handler):
        logger.debug("%s has no server handler, so streams don't watch for it.", sig.name)
        return

    def handle_shutdown(signum: int, frame: Optional[FrameType]) -> None:
        # A plain assignment: a signal handler must not take a lock that the
        # interrupted code may hold.
        _shutdown_state["shutting_down"] = True
        previous_handler(signum, frame)

    signal.signal(sig, handle_shutdown)


def _watch_for_shutdown() -> None:
    """
    Note when the server process is told to stop, so that open streams can end (#1127).

    On ``SIGTERM``, e.g. when a deploy replaces the pod, uvicorn stops accepting connections, but
    waits for open responses to finish, for up to its graceful shutdown timeout, and then cancels
    them, which logs ``Exception in ASGI application`` with a ``CancelledError`` traceback. A log
    stream never finishes on its own, so each stream ends itself instead, when
    :func:`_is_shutting_down` says so.

    Python only lets the main thread install signal handlers. Under uvicorn the stream runs in the
    event loop, on the main thread, after uvicorn has installed its own handlers, which the new
    ones call. Elsewhere, e.g. under Django's development server, which runs each request in a
    thread of its own, nothing is installed, and streams end only when the client disconnects.
    The handlers are installed once per process.
    """
    if _shutdown_state["watching"]:
        return
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in SHUTDOWN_SIGNALS:
        _chain_shutdown_handler(sig)
    _shutdown_state["watching"] = True


def _decode_redis_payload(raw: Union[bytes, bytearray, str, None]) -> str:
    """
    Normalize Redis pubsub or stream payloads into text.

    Redis messages may be bytes or strings depending on the client configuration
    and the source of the message (Pub/Sub vs stream). This helper ensures that
    the payload is always returned as a string for consistent processing in the
    log streaming view.

    :param raw: The raw payload from Redis, which may be a bytes, bytearray, or str.
    :type raw: Union[bytes, bytearray, str, None]
    :return: The decoded payload as a string.
    :rtype: str
    """
    return raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)


def _iter_sse_data_frames(data: str) -> Iterator[str]:
    """
    Render one payload into SSE data frames.

    SSE frames must be sent as lines prefixed with ``data:`` and terminated by a
    blank line. If the payload contains multiple lines, each line is sent as a
    separate ``data:`` line to ensure proper rendering in SSE clients.

    :param data: The log message payload to be sent as SSE frames.
    :type data: str
    :yields: Individual lines of the payload formatted as SSE data frames, followed by a blank line.
    :rtype: Iterator[str]
    """
    lines = data.splitlines() or [""]
    for line in lines:
        yield f"data: {line}\n"
    yield "\n"


STREAM_TRANSPORT_LOGGERS = ("asyncio", "redis", "uvicorn", "daphne")
"""
Loggers of the libraries that carry the stream itself.

Their DEBUG records describe the stream's own reads and writes, so forwarding them would echo each
streamed record back into the stream.
"""


def _should_skip_stream_internal_log(payload_text: str) -> bool:
    """
    Return True when a payload is the stream endpoint logging about itself.

    These records are implementation noise for dashboard users and should not
    be forwarded back into the same terminal stream: the stream's own records,
    and the DEBUG records of the libraries that carry it
    (:data:`STREAM_TRANSPORT_LOGGERS`). Every other record is forwarded,
    whatever its level, DEBUG included.

    :param payload_text: The log record, as JSON, or as plain text.
    :type payload_text: str
    :return: True if the record should not be streamed.
    :rtype: bool
    """
    stream_marker = f"{__name__}.stream_user_logs()"

    if stream_marker in payload_text:
        return True

    try:
        payload_json = std_json.loads(payload_text)
    except (ValueError, TypeError):
        return False

    if not isinstance(payload_json, dict):
        return False

    logger_name = str(payload_json.get("logger", ""))
    level = str(payload_json.get("level", payload_json.get("levelname", ""))).upper()
    message = str(payload_json.get("message", ""))
    if logger_name == __name__ or stream_marker in message:
        return True
    is_transport_logger = any(
        logger_name == name or logger_name.startswith(f"{name}.") for name in STREAM_TRANSPORT_LOGGERS
    )
    return level == "DEBUG" and is_transport_logger


def _min_log_level(request: HttpRequest) -> int:
    """
    Return the minimum log level of the records that a stream sends.

    The ``level`` query parameter is a Python log level name, such as ``DEBUG`` or ``info``.
    Without it, or when it isn't a log level name, the level is ``smarter_settings.log_level``.

    :param request: The stream's request.
    :type request: django.http.HttpRequest
    :return: The minimum log level, as a Python logging level number.
    :rtype: int
    """
    name = str(request.GET.get("level", "")).strip().upper()
    level = logging.getLevelNamesMapping().get(name)
    return level if level is not None else smarter_settings.log_level


def _is_below_level(payload_text: str, min_level: int) -> bool:
    """
    Return True when a payload is a log record below the minimum log level.

    Payloads that aren't JSON log records, or whose level isn't a log level name, are never below
    it, so that they are always streamed.

    :param payload_text: The log record, as JSON, or as plain text.
    :type payload_text: str
    :param min_level: The minimum log level, as a Python logging level number.
    :type min_level: int
    :return: True if the record should not be streamed.
    :rtype: bool
    """
    try:
        payload_json = std_json.loads(payload_text)
    except (ValueError, TypeError):
        return False
    if not isinstance(payload_json, dict):
        return False
    name = str(payload_json.get("level", payload_json.get("levelname", ""))).upper()
    level = logging.getLevelNamesMapping().get(name)
    return level is not None and level < min_level


def _request_id(request: HttpRequest) -> Optional[str]:
    """
    Return the request id whose records a stream sends, or None for every record.

    :param request: The stream's request. Its ``request_id`` query parameter is the request id.
    :type request: django.http.HttpRequest
    :return: The request id, or None when the parameter is missing or is not a valid request id.
    :rtype: Optional[str]
    """
    return valid_request_id(request.GET.get("request_id"))


def _is_other_request(payload_text: str, request_id: Optional[str]) -> bool:
    """
    Return True when a stream sends only one request's records, and a payload is not one of them.

    Payloads that aren't JSON log records carry no request id, so they are not the request's.

    :param payload_text: The log record, as JSON, or as plain text.
    :type payload_text: str
    :param request_id: The request id whose records are streamed, or None for every record.
    :type request_id: Optional[str]
    :return: True if the record should not be streamed.
    :rtype: bool
    """
    if not request_id:
        return False
    try:
        payload_json = std_json.loads(payload_text)
    except (ValueError, TypeError):
        return True
    return not isinstance(payload_json, dict) or payload_json.get("request_id") != request_id


def _session_key(request: HttpRequest) -> Optional[str]:
    """
    Return the chat session key whose records a stream sends, or None for every record.

    :param request: The stream's request. Its ``session_key`` query parameter is the session key.
    :type request: django.http.HttpRequest
    :return: The session key, or None when the parameter is missing or is not a valid session key.
    :rtype: Optional[str]
    """
    return valid_session_key(request.GET.get("session_key"))


def _is_other_session(payload_text: str, session_key: Optional[str]) -> bool:
    """
    Return True when a stream sends only one chat's records, and a payload is not one of them.

    Payloads that aren't JSON log records carry no session key, so they are not the chat's.

    :param payload_text: The log record, as JSON, or as plain text.
    :type payload_text: str
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :type session_key: Optional[str]
    :return: True if the record should not be streamed.
    :rtype: bool
    """
    if not session_key:
        return False
    try:
        payload_json = std_json.loads(payload_text)
    except (ValueError, TypeError):
        return True
    return not isinstance(payload_json, dict) or payload_json.get("session_key") != session_key


def _should_skip(
    payload_text: str, min_level: int, request_id: Optional[str], session_key: Optional[str] = None
) -> bool:
    """
    Return True when a stream does not send a payload.

    See :func:`_should_skip_stream_internal_log`, :func:`_is_below_level`, :func:`_is_other_request`
    and :func:`_is_other_session`.

    :param payload_text: The log record, as JSON, or as plain text.
    :type payload_text: str
    :param min_level: The minimum log level, as a Python logging level number.
    :type min_level: int
    :param request_id: The request id whose records are streamed, or None for every record.
    :type request_id: Optional[str]
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :type session_key: Optional[str]
    :return: True if the record should not be streamed.
    :rtype: bool
    """
    return (
        _should_skip_stream_internal_log(payload_text)
        or _is_below_level(payload_text, min_level)
        or _is_other_request(payload_text, request_id)
        or _is_other_session(payload_text, session_key)
    )


def _live_message_frames(
    message: Optional[SmarterDictType],
    min_level: int,
    request_id: Optional[str],
    session_key: Optional[str],
) -> list[str]:
    """
    Return the SSE frames that a stream sends for the result of one wait for a live message.

    A log record becomes its ``data:`` frames, unless the stream doesn't send it (see
    :func:`_should_skip`). When the wait ended with no log record, the frame is a keepalive comment,
    which keeps idle connections alive through proxies.

    :param message: What ``PubSub.get_message()`` returned: a message, or None when the wait ended
        without one.
    :type message: Optional[SmarterDictType]
    :param min_level: The minimum log level, as a Python logging level number.
    :type min_level: int
    :param request_id: The request id whose records are streamed, or None for every record.
    :type request_id: Optional[str]
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :type session_key: Optional[str]
    :return: The frames to send, none when the record is skipped.
    :rtype: list[str]
    """
    if not message or message.get("type") != "message":
        return [": keepalive\n\n"]
    raw = message.get("data", "")
    decoded = _decode_redis_payload(raw)
    if _should_skip(decoded, min_level, request_id, session_key):
        return []
    frames = list(_iter_sse_data_frames(decoded))
    return frames


async def _replay_stream_history(
    redis_cache: "Redis",
    channel: str,
    min_level: int = logging.NOTSET,
    request_id: Optional[str] = None,
    session_key: Optional[str] = None,
) -> AsyncIterator[str]:
    """
    Replay persisted Redis stream entries as SSE frames before live Pub/Sub.

    This helper reads the Redis stream associated with the supplied log
    channel and yields each stored payload using the same SSE framing as the
    live Pub/Sub path. Entries are fetched in batches using ``XRANGE`` and a
    moving lower-bound so that the stream backlog is replayed in order without
    re-emitting previously seen entries.

    :param redis_cache:
        Redis client obtained from ``django-redis``. The client must provide
        an ``xrange`` method compatible with Redis stream reads.
    :type redis_cache: redis.Redis
    :param channel:
        Redis Pub/Sub channel name whose persisted stream mirror should be
        replayed, for example ``"logs:User.admin"``.
    :type channel: str
    :param min_level:
        The minimum log level of the replayed records. Records below it are
        dropped. See :func:`_is_below_level`.
    :type min_level: int
    :param request_id:
        The request id whose records are replayed, or None for every record.
        See :func:`_is_other_request`.
    :type request_id: Optional[str]
    :param session_key:
        The chat session key whose records are replayed, or None for every
        record. See :func:`_is_other_session`.
    :type session_key: Optional[str]
    :yields:
        Individual SSE frame fragments for each persisted log payload. Each
        payload is emitted as one or more ``data:`` lines followed by a blank
        line terminator.
    :rtype: AsyncIterator[str]

    :raises redis.exceptions.RedisError:
        Propagated when the underlying Redis ``XRANGE`` call fails.

    :note:
        The function stops once Redis returns an empty batch, which indicates
        there are no more persisted entries to replay before switching to the
        live Pub/Sub stream.
    """
    key = stream_key(channel)
    upper_bound = "+"
    all_entries: list[Any] = []
    replayed_entries = 0

    while replayed_entries < STREAM_REPLAY_MAX_ENTRIES:
        # Cap each XREVRANGE call to avoid fetching more than what's left in our budget.
        remaining = STREAM_REPLAY_MAX_ENTRIES - replayed_entries
        batch_size = min(STREAM_REPLAY_BATCH_SIZE, remaining)

        # Read backwards from upper_bound so we can page through history in reverse
        # without re-fetching entries we've already seen.
        entries = await asyncio.to_thread(
            redis_cache.xrevrange,
            key,
            max=upper_bound,
            min="-",
            count=batch_size,
        )
        if not entries:
            # No more entries in the stream; stop paging.
            break

        replayed_entries += len(entries)

        for entry_id, payload in entries:
            # Redis field keys may be bytes or str depending on client decode settings.
            fields = payload or {}
            raw = fields.get("data", fields.get(b"data", ""))
            decoded = _decode_redis_payload(raw)
            if _should_skip(decoded, min_level, request_id, session_key):
                # Advance the cursor past this entry even though we're dropping it,
                # so the next batch starts from the correct position.
                upper_bound = f"({_decode_redis_payload(entry_id)}"
                continue
            try:
                all_entries.append(std_json.loads(decoded))
            except (ValueError, TypeError):
                # Not valid JSON — wrap it in a plain message envelope so the client
                # always receives a consistent object shape.
                all_entries.append({"message": decoded})
            # The "(" prefix makes the bound exclusive, preventing the current entry
            # from being returned again in the next XREVRANGE call.
            upper_bound = f"({_decode_redis_payload(entry_id)}"

    all_entries.reverse()

    yield f"event: bulk\ndata: {std_json.dumps(all_entries)}\n\n"


async def _log_event_stream(
    redis_cache: "Redis",
    pubsub: "PubSub",
    channel: str,
    min_level: int,
    request_id: Optional[str],
    session_key: Optional[str],
) -> AsyncIterator[str]:
    """
    Generator function that yields SSE frames for log streaming.

    This function first replays any persisted log entries from the Redis stream
    associated with the user's log channel, yielding each entry as SSE frames.
    After the backlog is replayed, it enters a loop that waits for new messages
    from the Redis Pub/Sub subscription. Incoming messages are also yielded as
    SSE frames. If no message is received within the Pub/Sub timeout, a keepalive
    comment is emitted to maintain the connection.

    When the Pub/Sub connection is lost, e.g. because Redis restarted, the
    generator logs a warning and ends the stream, rather than raising: the
    browser then reconnects after the ``retry`` hint, and gets a 503 while
    Redis is still unavailable.

    When the server process is told to stop, the generator ends the stream
    after its current wait for a message (at most
    :data:`STREAM_POLL_SECONDS`), so that uvicorn's graceful shutdown doesn't
    have to cancel it. The browser reconnects to a server that is still
    running. See :func:`_watch_for_shutdown`.

    The generator ensures that the Redis Pub/Sub connection is properly closed
    when the stream is terminated, even if exceptions occur during streaming.

    :param redis_cache: Redis client obtained from ``django-redis``, whose stream holds the backlog.
    :param pubsub: The Pub/Sub connection, already subscribed to ``channel``. Closed when the stream ends.
    :param channel: The user's log channel.
    :param min_level: The minimum log level of the streamed records. See :func:`_min_log_level`.
    :param request_id: The request id whose records are streamed, or None for every record.
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :yields:
        SSE-formatted strings representing log messages or keepalive comments.
    :rtype: AsyncIterator[str]
    """
    try:
        logger.debug("started.")
        _watch_for_shutdown()
        # Ask the browser to retry quickly if disconnected.
        yield "retry: 3000\n\n"

        try:
            async for event in _replay_stream_history(redis_cache, channel, min_level, request_id, session_key):
                yield event
        except RedisError:
            logger.exception("Failed to replay Redis stream history for log streaming.")

        while True:
            try:
                message = await asyncio.to_thread(
                    pubsub.get_message,
                    ignore_subscribe_messages=True,
                    timeout=STREAM_POLL_SECONDS,
                )
            except RedisError as e:
                # Redis restarted, or can't be reached: end the stream, and let the
                # browser reconnect after the retry hint. The exception's message names
                # Redis's host, so only its class is logged.
                logger.warning(
                    "lost the Redis connection (%s): ending the stream, so that the browser reconnects.",
                    type(e).__name__,
                )
                return

            if _is_shutting_down():
                # The server is stopping: end the stream before uvicorn's graceful
                # shutdown cancels it, and let the browser reconnect to another server.
                logger.info("the server is shutting down: ending the stream, so that the browser reconnects.")
                return

            for frame in _live_message_frames(message, min_level, request_id, session_key):
                yield frame
    finally:
        logger.info("closed.")
        try:
            await asyncio.to_thread(pubsub.close)
        except RedisError:
            logger.exception("Failed to close Redis pubsub connection for log streaming.", exc_info=True)


@login_required
def stream_user_logs(request: HttpRequest) -> Union[StreamingHttpResponse, HttpResponse]:
    """
    Stream per-user server logs over Server-Sent Events (SSE).

    This endpoint opens a Redis Pub/Sub subscription for the current user
    context and forwards incoming messages as SSE frames. When no message is
    available, keepalive comments are emitted so that long-lived connections
    remain active through reverse proxies.

    Only the records at or above the ``level`` query parameter, for example
    ``?level=DEBUG``, are streamed. Without it, the level is
    ``smarter_settings.log_level``. See :func:`_min_log_level`.

    With the ``request_id`` query parameter, only the records of that request are
    streamed. See :func:`_request_id`. With the ``session_key`` query parameter,
    only the records of that chat are streamed. See :func:`_session_key`.

    The view's own log entries identify the user by id, and mask the session key:
    the user context and the channel hold the username, and a session key lets
    anyone holding it continue the chat.

    :param request: Incoming HTTP request. The view requires authentication
        via :func:`django.contrib.auth.decorators.login_required`.
    :type request: django.http.HttpRequest
    :returns:
        A streaming SSE response when log streaming is available; otherwise a
        plain-text non-streaming response describing why streaming is disabled
        or unavailable.
    :rtype: Union[django.http.StreamingHttpResponse, django.http.HttpResponse]

    :status 200: Streaming response created successfully.
    :status 503: Redis is unavailable and a stream cannot be created.

    :responseheader Content-Type: ``text/event-stream`` for streaming responses.
    :responseheader Cache-Control: ``no-cache`` for streaming responses.
    :responseheader X-Accel-Buffering: ``no`` for streaming responses.

    :note:
        If ``smarter_settings.app_dashboard_server_logs_enable`` is false, the
        function returns a plain-text response and does not connect to Redis.
    """

    # either locates a user, or generates a unique job ID that is guaranteed to not have
    # any log data associated with it.
    user = get_resolved_user(request.user)
    user_id: Optional[int] = None
    if not user or not user.is_authenticated:
        user_context = job_id_factory()
    else:
        user_context = get_user_context(user)
        user_id = user.pk
    min_level = _min_log_level(request)
    request_id = _request_id(request)
    session_key = _session_key(request)
    masked_session_key = mask_identifier(session_key)

    if not smarter_settings.app_dashboard_server_logs_enable:
        return HttpResponse(
            "Log viewing in browser is disabled. Set environment variable "
            "'SMARTER_APP_DASHBOARD_SERVER_LOGS_ENABLE' to make log streaming visible.",
            content_type="text/plain",
        )

    try:
        redis_cache = get_redis_connection("default")
        pubsub = redis_cache.pubsub()
        channel = build_channel(user_context)
        pubsub.subscribe(channel)
        logger.info(
            "streaming to user_id=%s min_level=%s request_id=%s session_key=%s",
            user_id,
            logging.getLevelName(min_level),
            request_id,
            masked_session_key,
        )
    except RedisError:
        logger.exception(
            "Failed to connect to Redis for log streaming.",
            exc_info=True,
        )
        return HttpResponse(
            "Log stream is temporarily unavailable.",
            content_type="text/plain",
            status=HTTPStatus.SERVICE_UNAVAILABLE,
        )

    event_stream = _log_event_stream(redis_cache, pubsub, channel, min_level, request_id, session_key)
    response = StreamingHttpResponse(event_stream, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
