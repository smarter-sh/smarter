"""
The journal of a Proxy: one entry for each request that it forwards, refuses, or cannot forward.

Each entry's thing is ``Proxy`` and its command is ``passthrough``. Its request document has the
Proxy's name, the method, the path and the query, with its credentials redacted. Its response
document has the provider's status, the seconds that the request took and the token usage, or the
error of a request that failed.

While the Proxy's ``journal_bodies`` is on, which is the default, both documents also keep the
bodies: the prompt that the caller sent, and the completion that the provider returned, as JSON, as
text, or, for a server-sent event stream, as the list of its events. Credentials in them are
redacted (see :func:`smarter.lib.django.http.serializers.redact_body`), and a body larger than
:data:`~smarter.lib.django.http.serializers.MAX_SERIALIZED_BODY_SIZE` is kept only as its size. The
provider's API key is never in an entry: it is added to the headers, which the journal doesn't keep.

Entries are written only while the ``ENABLE_JOURNAL`` waffle switch is on, by the journal's Celery
task. A failure to journal never fails the request: it sends
:data:`~smarter.apps.core.journal.signals.journal_entry_failed`, whose receiver logs the gap.
"""

from typing import Optional
from urllib.parse import parse_qsl

from django.utils import timezone
from pydantic import JsonValue

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.signals import journal_entry_failed
from smarter.apps.core.journal.tasks.entries import SAMJournalEntryRecord
from smarter.apps.core.journal.tasks.queue import queue_journal_entry
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.http.serializers import (
    MAX_SERIALIZED_BODY_SIZE,
    REDACTED_VALUE,
    is_sensitive_body_key,
    serialize_body_bytes,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .exceptions import ProxyError
from .models import Proxy

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

SENSITIVE_QUERY_PARAMETERS = frozenset({"key"})
"""
Query parameters whose values a journal entry never keeps, besides those that name a credential.

Google Gemini accepts its API key as ``?key=``.
"""

STREAM_END = "[DONE]"
"""The data of the last event of an OpenAI-style stream, which is kept as it is, not parsed."""


class BodyCapture:
    """
    Keeps a body as it passes through, e.g. a provider's event stream, up to the size that the journal keeps.

    :param enabled: Whether to keep it. A disabled capture keeps nothing, and costs nothing.
    """

    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.size = 0
        self._chunks: list[bytes] = []

    def feed(self, chunk: bytes) -> None:
        """
        Keep a chunk, unless the body is already larger than the journal keeps.

        :param chunk: The next chunk of the body.
        """
        if not self.enabled:
            return
        self.size += len(chunk)
        if self.size <= MAX_SERIALIZED_BODY_SIZE:
            self._chunks.append(chunk)
        else:
            self._chunks = []

    @property
    def body(self) -> bytes:
        """The body, or empty bytes if it was larger than the journal keeps."""
        return b"".join(self._chunks)

    @property
    def is_too_large(self) -> bool:
        """Whether the body is larger than the journal keeps."""
        return self.size > MAX_SERIALIZED_BODY_SIZE


def journal_query(query_string: str) -> SmarterDictType:
    """
    Return a query string as a dict, with its credentials redacted.

    :param query_string: The query string, e.g. ``api-version=2024-10-21``.
    :returns: Each parameter's value, or its list of values if it is repeated.
    """
    retval: SmarterDictType = {}
    for name, value in parse_qsl(query_string, keep_blank_values=True):
        if name.lower() in SENSITIVE_QUERY_PARAMETERS or is_sensitive_body_key(name):
            value = REDACTED_VALUE
        if name not in retval:
            retval[name] = value
            continue
        values = retval[name]
        if not isinstance(values, list):
            values = [values]
            retval[name] = values
        values.append(value)
    return retval


def journal_event_stream(body: bytes) -> JsonValue:
    """
    Return a server-sent event stream as the list of its events' data, each parsed and redacted.

    :param body: The stream.
    :returns: The data of each event, e.g. a JSON chunk of a completion, or ``[DONE]``.
    """
    retval: list[JsonValue] = []
    text = body.decode("utf-8", errors="replace")
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        if payload == STREAM_END:
            retval.append(payload)
            continue
        event = serialize_body_bytes(payload.encode("utf-8"))
        retval.append(event)
    return retval


def journal_response_body(body: bytes, content_type: str, size: Optional[int] = None) -> JsonValue:
    """
    Return a provider's response body, for the journal.

    :param body: The body, or empty bytes if it was larger than the journal keeps.
    :param content_type: The response's content type.
    :param size: The body's size, if it is larger than ``body``.
    :returns: The parsed and redacted body, the list of a stream's events, or ``{"size": n}``.
    """
    if size is not None and size > MAX_SERIALIZED_BODY_SIZE:
        return {"size": size}
    if content_type.startswith("text/event-stream"):
        retval = journal_event_stream(body)
        return retval
    retval = serialize_body_bytes(body)
    return retval


# pylint: disable=too-many-arguments
def journal_proxy_request(
    proxy: Proxy,
    user_profile: UserProfile,
    method: str,
    path: str,
    *,
    query_string: str = "",
    request_body: bytes = b"",
    status: int,
    response: SmarterDictType,
    key: Optional[str] = None,
    api_key_locator: str = "",
    elapsed: Optional[float] = None,
) -> Optional[str]:
    """
    Queue the journal entry of one request that a Proxy forwarded, refused, or could not forward.

    Nothing is journaled while the ``ENABLE_JOURNAL`` switch is off. A failure sends
    :data:`~smarter.apps.core.journal.signals.journal_entry_failed`, and is never raised.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param method: The HTTP method, e.g. POST.
    :param path: The path, relative to the Proxy's base URL, e.g. chat/completions.
    :param query_string: The request's query string.
    :param request_body: The request's body, which is kept only while the Proxy's ``journal_bodies`` is on.
    :param status: The provider's HTTP status, or the error's.
    :param response: The response document: e.g. the status, elapsed seconds, usage, and body.
    :param key: The entry's key, which the request's charges carry, or None for a new one.
    :param api_key_locator: The record locator of the Smarter API key that sent the request, or empty.
    :param elapsed: The seconds that the request took, to the end of the provider's response, or None if not known.
    :returns: The entry's key, or None if nothing was journaled.
    """
    if not waffle.switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL):
        return None
    user_id = user_profile.user_id  # type: ignore[attr-defined]
    thing = SmarterJournalThings.PROXY.value
    command = SmarterJournalCliCommands.PASSTHROUGH.value
    response_data: JsonValue = None
    duration_ms: Optional[int] = None
    if elapsed is not None:
        duration_ms = round(elapsed * 1000)
    # pylint: disable=broad-exception-caught
    try:
        request: SmarterDictType = {
            "proxy": proxy.name,
            "method": method,
            "path": path,
            "query": journal_query(query_string),
        }
        if proxy.journal_bodies:
            request["body"] = serialize_body_bytes(request_body)
        response_data = json.to_jsonable(response)
        record = SAMJournalEntryRecord(
            key=key or new_journal_key(),
            resource_locator=proxy.record_locator,
            api_key_locator=api_key_locator,
            created_at=timezone.now(),
            user_id=user_id,
            thing=thing,
            command=command,
            status_code=status,
            duration_ms=duration_ms,
            request=json.to_jsonable(request),
            response=response_data,
        )
        queue_journal_entry(record)
    except Exception as e:
        # logged by smarter.apps.core.journal.receivers.journal_entry_failed_receiver().
        journal_entry_failed.send(
            sender=journal_proxy_request,
            user=user_id,
            thing=thing,
            command=command,
            status=status,
            request=None,
            response=response_data,
            error=e,
        )
        return None
    logger.debug("Proxy %s: journaled %s %s as %s", proxy.name, method, path, record.key)
    return record.key


def journal_error(error: ProxyError, elapsed: float) -> SmarterDictType:
    """
    Return the response document of a request that a Proxy refused, or could not forward.

    :param error: The error.
    :param elapsed: The seconds until the failure.
    :returns: The error's status and message, as :meth:`~smarter.apps.backoffice.proxy.exceptions.ProxyError.to_dict`
        returns them to the caller, and the seconds.
    """
    retval: SmarterDictType = {"status": int(error.status), "elapsed": round(elapsed, 3)}
    retval.update(error.to_dict())
    return retval


__all__ = [
    "BodyCapture",
    "journal_error",
    "journal_event_stream",
    "journal_proxy_request",
    "journal_query",
    "journal_response_body",
]
