"""
The view that streams a user's server logs to the browser, as Server-Sent Events (SSE).

The web console shows the logs in the Prompt Passthrough's Server Logs tab, and in Smarter Chat's Console.
:func:`stream_user_logs` first sends the user's stored records, then each new one as it is logged. Both come from Redis,
where :mod:`smarter.lib.logging.redis_log_handler` writes each user's records to a stream and a Pub/Sub channel of their
own.

The query string says which records to send:

- ``level``: those at or above a log level, e.g. ``?level=DEBUG``. The default is ``smarter_settings.log_level``.
  Smarter Chat's Sandbox mode asks for ``DEBUG``, and its Production mode for the default.
- ``request_id``: those of one request, which its ``X-Smarter-RequestId`` header tagged. The Prompt Passthrough follows
  each prompt that it sends this way. See :class:`smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware`.
- ``session_key``: those of one chat, i.e. of the requests to an LLMClient's api with that session key. The workbench's
  Console follows its chat this way.

The stream has these frames:

- ``retry: 3000``: once, when the browser connects, the milliseconds to wait before it reconnects;
- ``event: bulk``: once, the stored records, as one JSON list;
- ``data: <line>``: a new record. A record of several lines has a ``data:`` line for each, and a blank line ends it;
- ``: keepalive``: a comment, sent while nothing is logged, so that proxies don't close the connection.

It ends when its Redis connection is lost, or when the server process is told to stop, e.g. because a deployment
replaces the pod. The browser then reconnects, to a server that is running. Ending early also lets uvicorn shut down
without waiting for the stream: see :mod:`smarter.lib.django.http.shutdown`.
"""

import asyncio
import json as std_json  # one-line JSON: smarter.lib.json.dumps always indents
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, AsyncIterator, Iterator, Optional, Union

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, StreamingHttpResponse
from django_redis import get_redis_connection
from redis.exceptions import RedisError

from smarter.apps.core.account.models import get_resolved_user
from smarter.common.conf import smarter_settings
from smarter.common.utils import mask_identifier
from smarter.lib import logging
from smarter.lib.django.http.event_stream import event_stream_response
from smarter.lib.django.http.shutdown import is_shutting_down, watch_for_shutdown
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
"""The most stored records to read from Redis at a time."""

STREAM_REPLAY_MAX_ENTRIES = 2000
"""The most stored records that a new stream reads.

Those that the stream's filters leave out count too.
"""

STREAM_POLL_SECONDS = 5.0
"""
How long one wait for a live message lasts, in seconds.

After each wait, the stream sends a keepalive when nothing arrived, and ends when the server is
shutting down. It is well below uvicorn's 30 second graceful shutdown
(``--timeout-graceful-shutdown`` in the Helm chart's ``deployment-api.yaml``), so an open stream
never holds a stopping pod until uvicorn cancels it (#1127).
"""


def _decode_redis_payload(raw: Union[bytes, bytearray, str, None]) -> str:
    """
    Normalize Redis pubsub or stream payloads into text.

    Redis messages may be bytes or strings depending on the client configuration
    and the source of the message (Pub/Sub vs stream). This helper ensures that
    the payload is always returned as a string for consistent processing in the
    log streaming view.

    :param raw: The raw payload from Redis, which may be a bytes, bytearray, or str.
    :returns: The decoded payload as a string.
    """
    return raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)


def _iter_sse_data_frames(data: str) -> Iterator[str]:
    """
    Render one payload into SSE data frames.

    SSE frames must be sent as lines prefixed with ``data:`` and terminated by a
    blank line. If the payload contains multiple lines, each line is sent as a
    separate ``data:`` line to ensure proper rendering in SSE clients.

    :param data: The log message payload to be sent as SSE frames.
    :yields: Individual lines of the payload formatted as SSE data frames, followed by a blank line.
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
    :returns: True if the record should not be streamed.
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
    :returns: The minimum log level, as a Python logging level number.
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
    :param min_level: The minimum log level, as a Python logging level number.
    :returns: True if the record should not be streamed.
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
    :returns: The request id, or None when the parameter is missing or is not a valid request id.
    """
    return valid_request_id(request.GET.get("request_id"))


def _is_other_request(payload_text: str, request_id: Optional[str]) -> bool:
    """
    Return True when a stream sends only one request's records, and a payload is not one of them.

    Payloads that aren't JSON log records carry no request id, so they are not the request's.

    :param payload_text: The log record, as JSON, or as plain text.
    :param request_id: The request id whose records are streamed, or None for every record.
    :returns: True if the record should not be streamed.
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
    :returns: The session key, or None when the parameter is missing or is not a valid session key.
    """
    return valid_session_key(request.GET.get("session_key"))


def _is_other_session(payload_text: str, session_key: Optional[str]) -> bool:
    """
    Return True when a stream sends only one chat's records, and a payload is not one of them.

    Payloads that aren't JSON log records carry no session key, so they are not the chat's.

    :param payload_text: The log record, as JSON, or as plain text.
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :returns: True if the record should not be streamed.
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
    :param min_level: The minimum log level, as a Python logging level number.
    :param request_id: The request id whose records are streamed, or None for every record.
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :returns: True if the record should not be streamed.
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
    :param min_level: The minimum log level, as a Python logging level number.
    :param request_id: The request id whose records are streamed, or None for every record.
    :param session_key: The chat session key whose records are streamed, or None for every record.
    :returns: The frames to send, none when the record is skipped.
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
    Send the user's stored log records, as one SSE frame, before the live ones.

    It reads the Redis stream backwards, in batches, so that a long history gives the newest records, then sends them
    oldest first. The frame is ``event: bulk``, whose data is a JSON list. A stored payload that isn't JSON is sent as
    ``{"message": <payload>}``.

    :param redis_cache: The Redis client, from ``django-redis``.
    :param channel: The Pub/Sub channel of the user's logs, whose stored copy is read, e.g. ``logs:User.admin``.
    :param min_level: The minimum log level, as a Python logging level number.
    :param request_id: The request id whose records are sent, or None for every record.
    :param session_key: The chat session key whose records are sent, or None for every record.
    :yields: The one frame, whose list is empty if no record is stored.
    :raises redis.exceptions.RedisError: If the records can't be read.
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
    Yield the frames of a log stream: the stored records, then the live ones, until the stream ends.

    The stream ends when:

    - the browser disconnects;
    - the Redis connection is lost, which is logged as a warning. The browser reconnects after the ``retry`` hint, and
      gets a 503 while Redis is still unavailable;
    - the server process is told to stop, at most :data:`STREAM_POLL_SECONDS` later.

    Stored records that can't be read are logged as an error, and the live ones follow.

    :param redis_cache: The Redis client, from ``django-redis``, whose stream holds the stored records.
    :param pubsub: The Pub/Sub connection, already subscribed to ``channel``. It is closed when the stream ends.
    :param channel: The user's log channel.
    :param min_level: The minimum log level, as a Python logging level number.
    :param request_id: The request id whose records are sent, or None for every record.
    :param session_key: The chat session key whose records are sent, or None for every record.
    :yields: The frames. The module's docstring lists them.
    """
    try:
        logger.debug("started.")
        watch_for_shutdown()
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

            if is_shutting_down():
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
    Stream the signed-in user's server logs to the browser.

    The ``level``, ``request_id`` and ``session_key`` query parameters filter the records: see the module's docstring.

    The view's own log entries identify the user by id, and mask the session key, because a session key lets anyone who
    holds it continue the chat.

    :param request: The request.
    :returns: The stream, as ``text/event-stream``. While ``smarter_settings.app_console_server_logs_enable`` is false,
        it is a plain text response that says so, and a 503 if Redis is unavailable.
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

    if not smarter_settings.app_console_server_logs_enable:
        return HttpResponse(
            "Log viewing in browser is disabled. Set environment variable "
            "'SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE' to make log streaming visible.",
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
    return event_stream_response(event_stream)
