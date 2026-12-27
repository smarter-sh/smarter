"""
The JSON responses of the Smarter api, and the record that the Smarter Journal keeps of each one.

An organization that runs AI applications has to be able to answer questions about them later. Who changed this
Guardrail, and when? What exactly did a student ask, and what did the LLMClient answer? Which API key made the prompts
on last month's invoice? The Smarter Journal is the record that answers them: one
:class:`~smarter.apps.core.journal.models.SAMJournal` entry per response, with the request, the response, the user, the
API key, the status and the duration.

A record is only useful if it is complete, so journaling isn't left to each view. A view that returns one of this
module's responses is journaled, and the client receives the same JSON structure from every command.

**What it provides**

- :class:`SmarterJournaledJsonResponse` is the response of a request that succeeded. It adds two keys to the view's
  data: ``api``, the version of the api, and ``metadata``, which names the command, the kind of resource, and the
  journal entry's key.
- :class:`SmarterJournaledJsonErrorResponse` is the response of a request that failed. It describes the exception under
  an ``error`` key, in the format that the ``smarter`` command line displays, and logs it.
- :func:`journal_user_id`, :func:`journal_duration_ms`, :func:`journal_field` and :func:`json_response_kwargs` prepare
  the values of the entry and the response.
- :func:`warn_if_unlinked_prompt` logs a warning about a prompt whose charges can't be traced to its entry.

**How it works**

For example, a user runs ``smarter describe guardrail no-medical-advice``:

1. The Guardrail's broker reads the resource, and returns a :class:`SmarterJournaledJsonResponse` with its manifest,
   ``thing="Guardrail"`` and ``command="describe"``.
2. The response chooses the key of its journal entry. Within a
   :func:`~smarter.apps.core.journal.context.journal_context`, it is the context's key. The charges for a prompt carry
   the same key, so a usage report can trace each charge to the prompt that caused it. Otherwise, the key is new.
3. :func:`~smarter.apps.core.journal.tasks.queue.queue_journal_entry` queues the entry, and a Celery worker saves it, so
   that the user doesn't wait for the database.
4. The user receives the manifest, and the key with which an administrator can find the entry:

.. code-block:: json

    {
        "data": {"apiVersion": "smarter.sh/v1", "kind": "Guardrail"},
        "api": "smarter.sh/v1",
        "metadata": {"command": "describe", "thing": "Guardrail", "key": "4f1c...e9a2"}
    }

If the Guardrail doesn't exist, the user receives a :class:`SmarterJournaledJsonErrorResponse` with the status 404, and
that is journaled too.

**Rules**

- Entries are saved only while the ``ENABLE_JOURNAL`` waffle switch is on. While it is off, the response is the same,
  but its metadata has no key.
- The entry may not exist yet when the client receives its key, because the worker saves it afterwards. If the Celery
  broker is unavailable, the entry is saved immediately instead.
- A journal that fails never fails the request. The user receives the response without a key, and the
  ``journal_entry_failed`` signal reports the missing entry.
- A server error (5xx) is logged at ERROR with its stack trace, and a client error (4xx) at WARNING without it.
"""

import time
from http import HTTPStatus
from json import JSONEncoder
from typing import Any, Optional, Union

from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from pydantic import JsonValue

from smarter.apps.core.platform.api.token_authentication import authenticated_api_key
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import is_authenticated_request, mask_url_query
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.http.serializers import (
    HttpAnonymousRequestSerializer,
    HttpAuthenticatedRequestSerializer,
)
from smarter.lib.typing import SmarterDictType

from .context import (
    current_journal_key,
    current_journal_started,
    current_resource_locator,
    new_journal_key,
)
from .contract.models import (
    SAMJournalApiEnvelope,
    SAMJournalApiErrorBody,
    SAMJournalApiErrorResponse,
    SAMJournalApiMetadata,
)
from .enum import SmarterJournalCliCommands, SmarterJournalThings
from .middleware import request_started
from .signals import journal_entry_failed
from .tasks.entries import SAMJournalEntryRecord
from .tasks.queue import queue_journal_entry

logger = logging.getSmarterLogger(__name__)

JSON_RESPONSE_KWARGS = frozenset({"content_type", "status", "headers", "reason"})
"""The keyword arguments of a journaled response that are passed on to :class:`django.http.JsonResponse`."""


def journal_user_id(request: HttpRequest) -> Optional[int]:
    """
    Return the id of the request's user, for ``SAMJournal.user``.

    :param request: The request.
    :returns: The user's id, or None for an anonymous request, or a request without a user, e.g. an
        ``ASGIRequest`` that no authentication middleware saw.
    """
    # an authenticated request has a user, who isn't anonymous.
    if not is_authenticated_request(request):
        return None
    user_id: Optional[int] = request.user.pk
    return user_id


def journal_duration_ms(request: HttpRequest) -> Optional[int]:
    """
    Return how long a request has taken so far, for ``SAMJournal.duration_ms``.

    :param request: The request.
    :returns: The milliseconds since the request started, or, for a request that Smarter made for itself, since its
        :func:`~smarter.apps.core.journal.context.journal_context` was opened. None if neither is known.
    """
    started = request_started(request)
    if started is None:
        started = current_journal_started()
    if started is None:
        return None
    elapsed = time.monotonic() - started
    duration_ms = round(elapsed * 1000)
    return duration_ms


def warn_if_unlinked_prompt(
    thing: Optional[Union[SmarterJournalThings, str]], command: Optional[Union[SmarterJournalCliCommands, str]]
) -> None:
    """
    Warn when an LLMClient's prompt is journaled outside a :func:`~smarter.apps.core.journal.context.journal_context`.

    Its entry then gets a key of its own, which none of the prompt's charges carry: the charges are aggregated and
    deleted, and no usage report can say who made the prompt. Every LLMClient prompt should open a context before it
    calls the LLM (see :class:`~smarter.apps.frontoffice.llmclient.api.v1.views.base.LLMClientApiBaseViewSet`).

    :param thing: The entry's thing.
    :param command: The entry's command.
    """
    if current_journal_key() is not None:
        return
    if journal_field(thing) != str(SmarterJournalThings.LLM_CLIENT):
        return
    if journal_field(command) != str(SmarterJournalCliCommands.PROMPT):
        return
    logger.warning(
        "an LLMClient prompt was journaled outside a journal context: its charges can't be linked to its entry, "
        "so the usage reports can't attribute them. resource_locator=%s",
        current_resource_locator() or "(none)",
    )


def journal_field(value: Optional[Union[SmarterJournalThings, SmarterJournalCliCommands, str]]) -> str:
    """
    Return the value of ``SAMJournal.thing`` or ``SAMJournal.command``.

    :param value: The thing or command that the view passed.
    :returns: The value as a string, as Django would save it, or blank if the view passed none: the
        columns are blank, not NULL.
    """
    if value is None:
        return ""
    return str(value)


def json_response_kwargs(kwargs: SmarterDictType) -> SmarterDictType:
    """
    Return the keyword arguments that :class:`django.http.JsonResponse` accepts.

    :param kwargs: The keyword arguments of a journaled response.
    :returns: Those named in :data:`JSON_RESPONSE_KWARGS`. The rest are ignored.
    """
    response_kwargs: SmarterDictType = {}
    for key, value in kwargs.items():
        if key in JSON_RESPONSE_KWARGS:
            response_kwargs[key] = value
    return response_kwargs


class SmarterJournaledJsonResponse(JsonResponse, SmarterHelperMixin):
    """
    A successful JSON response of the Smarter API, which records itself in the Smarter Journal.

    The platform keeps a record of what people and programs ask of it, so that an organization can later see who changed
    a Guardrail, or what an LLM told a customer. A view takes part by returning this class in place of Django's
    :class:`~django.http.JsonResponse`. The brokers return it for each command of the ``smarter`` command line, and an
    LLMClient for each prompt.

    The class does two things with the view's data:

    - **It adds an envelope**, the same for every response: ``api``, the version of the API, and ``metadata``, which
      contains the command, the thing, and the key of the journal entry
      (:class:`~smarter.apps.core.journal.contract.models.SAMJournalApiEnvelope`).
    - **It queues a journal entry**, while the ``ENABLE_JOURNAL`` waffle switch is on: the request, the response, the
      user, the API key, the status and the duration. A Celery worker saves it, so the client may receive the key a
      moment before the entry exists.

    For example, a broker describes a Guardrail:

    .. code-block:: python

        SmarterJournaledJsonResponse(
            request=request,
            data={"data": manifest},
            thing=SmarterJournalThings.GUARDRAIL,
            command=SmarterJournalCliCommands.DESCRIBE,
        )

    The client receives::

        {
            "data": {...},
            "api": "smarter.sh/v1",
            "metadata": {"command": "describe", "thing": "Guardrail", "key": "4f1c...e9a2"}
        }

    **What a caller should know**

    - The envelope is added to the dict that the caller passes, so that dict changes.
    - A list is sent without an envelope, so its client never learns the key. The entry is saved nevertheless.
    - ``key`` is absent while the journal is off, and if the entry could be neither queued nor saved. The response
      itself is sent in any case.
    - To give the entry the same key as the request's charges, build the response inside a
      :func:`~smarter.apps.core.journal.context.journal_context`.
    - For a request that failed, return a :class:`SmarterJournaledJsonErrorResponse`.

    :param request: The request that is being answered.
    :param data: The response's data. A dict gets the ``api`` and ``metadata`` keys. A list is sent as it is. Anything
        else is first wrapped as ``{"response": data}``.
    :param encoder: The JSON encoder. The default is :class:`smarter.lib.json.SmarterJSONEncoder`.
    :param safe: Django's ``safe``, which has no effect here: a dict is always accepted, and so is a list.
    :param thing: The kind of resource that the response is about, or None.
    :param command: The command that was carried out, or None.
    :param json_dumps_params: Additional keyword arguments for ``json.dumps()``.
    :param status: The HTTP status. The default is 200.
    :param kwargs: ``content_type``, ``headers`` and ``reason`` are passed to :class:`~django.http.JsonResponse`. Any
        others are ignored.

    See :doc:`/smarter-framework/developer-reference/smarter-journal/model` for the model of the journal entry.
    """

    # the arguments of JsonResponse, and the journal's.
    # pylint: disable=too-many-arguments,too-many-positional-arguments
    def __init__(
        self,
        request: HttpRequest,
        data: Any,
        encoder: type[JSONEncoder] = json.SmarterJSONEncoder,
        safe: bool = True,
        thing: Optional[Union[SmarterJournalThings, str]] = None,
        command: Optional[SmarterJournalCliCommands] = None,
        json_dumps_params: Optional[SmarterDictType] = None,
        status: int = HTTPStatus.OK.value,
        **kwargs,
    ):
        if not isinstance(data, (dict, list)):
            # wrap any other data, e.g. a string, before adding the api version and metadata to it.
            data = {"response": data}
        envelope = SAMJournalApiEnvelope.build(command=command, thing=thing)
        if isinstance(data, dict):
            data.update(envelope.dump())

        if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_JOURNAL):
            key = self.journal(request, data, thing, command, status)
            if key is not None and isinstance(data, dict):
                # add the journal's key to the metadata, which keeps its command and thing.
                envelope.metadata = SAMJournalApiMetadata(
                    command=envelope.metadata.command,
                    thing=envelope.metadata.thing,
                    key=key,
                )
                data.update(envelope.dump())

        response_kwargs = json_response_kwargs(kwargs)
        is_safe = safe and isinstance(data, dict)
        super().__init__(
            data=data,
            encoder=encoder,
            safe=is_safe,
            json_dumps_params=json_dumps_params,
            status=status,
            **response_kwargs,
        )

    # pylint: disable=too-many-arguments,too-many-positional-arguments
    def journal(
        self,
        request: HttpRequest,
        data: Union[SmarterDictType, list[Any]],
        thing: Optional[Union[SmarterJournalThings, str]],
        command: Optional[SmarterJournalCliCommands],
        status: int,
    ) -> Optional[str]:
        """
        Queue the journal entry of the response, to be saved by a Celery worker.

        The entry's key is that of the current :func:`~smarter.apps.core.journal.context.journal_context`, which the
        charges of the request have too, or a new one outside a context. It is chosen here, before the entry is saved,
        so that the response can contain it.

        If the entry can be neither queued nor saved, the method sends ``journal_entry_failed``, whose receiver logs the
        gap in the journal, and the client receives the response without a key.

        :param request: The request.
        :param data: The response's data, with its envelope.
        :param thing: The kind of resource that the response is about.
        :param command: The command that was carried out.
        :param status: The HTTP status of the response.
        :returns: The entry's key, or None if the entry could not be queued.
        """
        user_id = journal_user_id(request)
        is_authenticated = user_id is not None
        request_data = self.serialized_request(request, is_authenticated)
        response_data: JsonValue = None
        # pylint: disable=broad-exception-caught
        try:
            response_data = json.to_jsonable(data)
            warn_if_unlinked_prompt(thing, command)
            key = current_journal_key() or new_journal_key()
            api_key = authenticated_api_key(request)
            api_key_locator = api_key.record_locator if api_key is not None else ""
            record = SAMJournalEntryRecord(
                key=key,
                resource_locator=current_resource_locator(),
                api_key_locator=api_key_locator,
                created_at=timezone.now(),
                user_id=user_id,
                thing=journal_field(thing),
                command=journal_field(command),
                status_code=status,
                duration_ms=journal_duration_ms(request),
                request=json.to_jsonable(request_data),
                response=response_data,
            )
            queue_journal_entry(record)
        except Exception as e:
            # logged by smarter.apps.core.journal.receivers.journal_entry_failed_receiver().
            journal_entry_failed.send(
                sender=self.__class__,
                user=user_id,
                thing=str(thing),
                command=str(command),
                status=status,
                request=request,
                response=response_data,
                error=e,
            )
            return None
        return record.key

    def serialized_request(self, request: HttpRequest, is_authenticated: bool) -> SmarterDictType:
        """
        Return the request, serialized for the journal.

        :param request: The request.
        :param is_authenticated: Whether the request's user is authenticated, whose username is then
            serialized too.
        :returns: The serialized request, or an empty dict if it could not be serialized, e.g. an
            ``ASGIRequest`` without ``GET``.
        """
        serializer_class: type[HttpAnonymousRequestSerializer] = HttpAnonymousRequestSerializer
        if is_authenticated:
            serializer_class = HttpAuthenticatedRequestSerializer
        try:
            serialized: SmarterDictType = serializer_class(request).data
        except AttributeError:
            url = mask_url_query(self.smarter_build_absolute_uri(request)) or "Unknown URL"
            logger.error("%s could not serialize the request for %s", serializer_class.__name__, url)
            return {}
        return serialized


class SmarterJournaledJsonErrorResponse(SmarterJournaledJsonResponse):
    """
    The JSON response to a request that failed: what went wrong, in the form that the ``smarter`` command line displays.

    A person who runs ``smarter apply`` with a mistake in the manifest needs to read what to correct, and support needs
    to find out later what happened. A view that catches an exception returns this response. It describes the exception
    under ``error`` (:class:`~smarter.apps.core.journal.contract.models.SAMJournalApiErrorBody`), logs it, and is
    journaled like any other response. All commands of the command-line API use it, so the client needs only one way to
    display an error.

    For example, the Guardrail of a ``describe`` doesn't exist. The client receives::

        {
            "error": {
                "errorClass": "SAMBrokerNotFoundError",
                "stacktrace": "...",
                "description": "Guardrail example not found",
                "status": 404,
                "args": "url=https://...",
                "cause": "Python Exception",
                "context": "thing=Guardrail, command=describe",
                "thing": "Guardrail",
                "command": "describe"
            },
            "api": "smarter.sh/v1",
            "metadata": {"command": "describe", "thing": "Guardrail", "key": "4f1c...e9a2"}
        }

    **What is logged**

    - A server error (5xx) is a fault of the platform. It is logged at ERROR, with its stack trace.
    - A client error (4xx), e.g. an invalid API key or a rejected manifest, is expected. It is logged at WARNING,
      without the stack trace.

    **What the client doesn't receive**

    - The stack trace, if ``include_stack_trace`` is False. Pass False wherever a browser may receive the response, as
      the APIs of Smarter Chat do. The trace of a server error is still logged.
    - The chat's session key in the request's URL, which is masked in the response, in the journal and in the log.

    :param request: The request that failed.
    :param e: The exception, or None.
    :param encoder: The JSON encoder. The default is :class:`smarter.lib.json.SmarterJSONEncoder`.
    :param safe: Passed to :class:`SmarterJournaledJsonResponse`.
    :param thing: The kind of resource that the request was about, or None.
    :param command: The command that failed, or None.
    :param json_dumps_params: Additional keyword arguments for ``json.dumps()``.
    :param stack_trace: The stack trace of the exception, as text.
    :param description: An explanation for a person. The default is the exception's ``message``, if it has one, as a
        :class:`~smarter.common.exceptions.SmarterException` does.
    :param status: The HTTP status. The default is 500, which also replaces 0 and None.
    :param include_stack_trace: Whether the response contains the stack trace. The default is True.
    :param client_note: A note for the person who reads the response, which begins its description, e.g.
        :data:`smarter.apps.backoffice.api.v1.cli.views.base.BUG_REPORT`. It is never logged. The default is None.
    :param kwargs: Passed to :class:`SmarterJournaledJsonResponse`.
    """

    # the arguments of SmarterJournaledJsonResponse, and the error's.
    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    def __init__(
        self,
        request: HttpRequest,
        e: Optional[Exception],
        encoder: type[JSONEncoder] = json.SmarterJSONEncoder,
        safe: bool = True,
        thing: Optional[Union[SmarterJournalThings, str]] = None,
        command: Optional[SmarterJournalCliCommands] = None,
        json_dumps_params: Optional[SmarterDictType] = None,
        stack_trace: str = "No stack trace available.",
        description: Optional[str] = None,
        status: int = HTTPStatus.INTERNAL_SERVER_ERROR.value,
        include_stack_trace: bool = True,
        client_note: Optional[str] = None,
        **kwargs,
    ):
        error_class = "Unknown Exception"
        if e is not None:
            error_class = e.__class__.__name__
        if description is None:
            # SmarterException and its subclasses have a message.
            description = getattr(e, "message", None)

        # the error is journaled and sent to the client: a chat's session key in the url is masked.
        url = mask_url_query(self.smarter_build_absolute_uri(request)) or "Unknown URL"
        if not status:
            status = HTTPStatus.INTERNAL_SERVER_ERROR.value
        args = "url=" + url
        cause = "Python Exception"
        if e is not None and e.__cause__ is not None:
            cause = f"{type(e.__cause__).__name__}: {e.__cause__}"
        context = "thing=" + str(thing) + ", command=" + str(command)
        error_description = None
        if description is not None:
            error_description = str(description)
        error_response = SAMJournalApiErrorResponse(
            error=SAMJournalApiErrorBody(
                errorClass=error_class,
                stacktrace=stack_trace,
                description=error_description,
                status=status,
                args=json.to_jsonable(args),
                cause=cause,
                context=context,
                thing=str(thing),
                command=str(command),
            )
        )
        if int(status) >= HTTPStatus.INTERNAL_SERVER_ERROR:
            # the server failed: log it with its stack trace, which, when include_stack_trace is
            # False, is never sent to the client.
            logger.error("%s", SmarterFormattedText.json(error_response.dump()))
        else:
            # the client's request was rejected, e.g. an invalid api key (401) or manifest (400):
            # expected, so a warning, and its stack trace is noise.
            logger.warning("%s", SmarterFormattedText.json(error_response.dump(include_stack_trace=False)))
        client_response = error_response.with_note(client_note)
        data = client_response.dump(include_stack_trace=include_stack_trace)

        super().__init__(
            request=request,
            thing=thing,
            command=command,
            data=data,
            encoder=encoder,
            safe=safe,
            json_dumps_params=json_dumps_params,
            status=status,
            **kwargs,
        )
