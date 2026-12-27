"""
The ninth layer of the abstract broker: the JSON with which it answers a command.

The ``smarter`` command line displays the answers of all kinds in the same way, so all brokers build them here. An
answer has the command's result in ``data``, a sentence for the person in ``message``, and the reason for a failure in
``error``.

Each response is a :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse`, and is therefore recorded in
the Smarter Journal. The layer adds the resource's record locator to the entry, with which somebody can later find what
happened to one resource.

- ``json_response_ok()`` is for a command that succeeded.
- ``json_response_err()`` is for an exception.
- The other ``json_response_err_*()`` methods are for the failures that every kind has, such as a resource that was not
  found, each with its own HTTP status.
"""

import traceback
from http import HTTPStatus
from typing import (
    Optional,
)

import inflect
from django.http import HttpRequest

from smarter.apps.core.journal.context import journal_resource
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.lib import logging
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerError,
    SAMBrokerInternalError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
    SAMBrokerReadOnlyError,
)
from smarter.lib.manifest.broker.result import CliApiLogs, SAMBrokerCommandResult
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType

from .readiness import BrokerReadiness
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)

inflect_engine = inflect.engine()


class BrokerResponses(BrokerReadiness[ModelT, MetaModelT]):
    """
    The journaled JSON responses of a broker's commands.

    It is the ninth layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    A command ends with one of the methods:

    .. code-block:: python

        def deploy(self, request, *args, **kwargs):
            command = SmarterJournalCliCommands.DEPLOY
            if self.orm_instance is None:
                return self.json_response_err_notfound(command=command)
            ...
            return self.json_response_ok(command=command, data=self.command_result())
    """

    def _retval(
        self,
        data: Optional[SmarterDictType] = None,
        error: Optional[SmarterDictType] = None,
        message: Optional[str] = None,
    ) -> SmarterDictType:
        """
        Return the body of a response, without the keys that have no value.

        :param data: The command's result.
        :param error: The error.
        :param message: The message that the CLI displays.
        :returns: A dict with ``data``, ``error`` and ``message``, each present only if it is not empty.
        """
        retval: SmarterDictType = {}
        if data:
            retval[SmarterJournalApiResponseKeys.DATA] = data
        if error:
            retval[SmarterJournalApiResponseKeys.ERROR] = error
        if message:
            retval[SmarterJournalApiResponseKeys.MESSAGE] = message

        return retval

    def _request_or_raise(self, command: SmarterJournalCliCommands) -> HttpRequest:
        """
        Return the broker's request, which every journaled response requires.

        :param command: The command that was executed.
        :returns: The request.
        :raises SAMBrokerError: If the broker has no request.
        """
        if self.request is None:
            raise SAMBrokerError(
                message="Cannot create JSON response without a valid request object",
                thing=self.thing,
                command=command,
            )
        return self.request

    def _error_without_exception(self, error_class: type, message: str) -> SmarterDictType:
        """
        Return the ``error`` of a response for an error that the broker reports without raising an exception.

        It has the same keys as the error of a raised exception. Those that only an exception can fill, such as the
        stack trace, are None.

        :param error_class: The class of the error, e.g.
            :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotFoundError`.
        :param message: The error's description.
        :returns: The error.
        """
        error = {
            SmarterJournalApiResponseErrorKeys.ERROR_CLASS: error_class.__name__,
            SmarterJournalApiResponseErrorKeys.STACK_TRACE: None,
            SmarterJournalApiResponseErrorKeys.DESCRIPTION: message,
            SmarterJournalApiResponseErrorKeys.STATUS: "",
            SmarterJournalApiResponseErrorKeys.ARGS: None,
            SmarterJournalApiResponseErrorKeys.CAUSE: None,
            SmarterJournalApiResponseErrorKeys.CONTEXT: None,
        }
        return error

    def json_response_logs(self, logs: str = "") -> SmarterJournaledJsonResponse:
        """
        Return the successful response of ``logs``, whose data is the contract's ``CliApiLogs``.

        Every ``logs`` response has ``data.logs``. A kind that keeps no logs passes nothing, and its logs are an empty
        string. A kind whose logs are not implemented raises
        :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotImplementedError` instead, which is answered with
        ``501``.

        :param logs: The resource's logs, as text.
        :returns: The journaled response, whose data is ``{"logs": logs}``.
        :raises SAMBrokerError: If the broker has no request.
        """
        command = SmarterJournalCliCommands.LOGS
        data = CliApiLogs(logs=logs).model_dump()
        return self.json_response_ok(command=command, data=data)

    JOURNAL_RESOURCE_COMMANDS = (
        SmarterJournalCliCommands.APPLY,
        SmarterJournalCliCommands.DELETE,
        SmarterJournalCliCommands.DEPLOY,
        SmarterJournalCliCommands.DESCRIBE,
        SmarterJournalCliCommands.LOGS,
        SmarterJournalCliCommands.UNDEPLOY,
    )
    """The commands that act on one named resource, whose journal entries name it: see :meth:`journal_resource_locator`."""

    def journal_resource_locator(self, command: Optional[SmarterJournalCliCommands]) -> str:
        """
        Return the record locator of the resource that a command acts on, for ``SAMJournal.resource_locator``.

        The locator is that of the ORM meta instance, e.g. a plugin's ``PluginMeta``, or else of the ORM instance. The
        charges and usage reports of the resource use the same one, so they can be joined with the journal. The locator
        is kept once found. A caller that looks it up before a deletion, as the CLI's delete view does, can therefore
        still journal the response afterwards.

        :param command: The command.
        :returns: The locator, or an empty string if the command concerns no single resource, such as ``get``, or the
            resource does not exist.
        """
        if command not in self.JOURNAL_RESOURCE_COMMANDS:
            return ""
        if self._journal_resource_locator:
            return self._journal_resource_locator
        instance = self._orm_meta_instance or self._orm_instance
        if instance is None and self.name:
            # pylint: disable=broad-exception-caught
            try:
                instance = self.orm_meta_instance or self.orm_instance
            except Exception as e:
                # the journal entry only loses its locator: the command's own response reports any error.
                logger.debug("%s %s has no instance for its journal entry: %s", self.kind, self.name, e)
                return ""
        if instance is None or instance.pk is None:
            return ""
        record_locator = getattr(instance, "record_locator", "")
        if not isinstance(record_locator, str):
            return ""
        self._journal_resource_locator = record_locator
        return record_locator

    def confidential_message(self) -> Optional[str]:
        """
        Return a message about the last command for the person who sent it, and for nobody else.

        It is for a secret that Smarter shows only once, such as the token of a new API key. The ``apply`` endpoint of
        the CLI's API adds it to the response after the response was journaled, so neither the Smarter Journal nor the
        log contains it. A broker that is called from elsewhere, e.g. on behalf of an LLM, never returns it with its
        response.

        :returns: The message, or None, which is the default.
        """
        return None

    def json_response_ok(
        self, command: SmarterJournalCliCommands, data: Optional[SmarterDictType] = None, message: Optional[str] = None
    ) -> SmarterJournaledJsonResponse:
        """
        Return the response of a successful command, and journal it.

        The response to ``describe`` gets the resource's ``status.dependencies`` here, if the data has a ``status``. If
        they cannot be determined, a warning is logged, and the response omits them.

        :param command: The command that was executed.
        :param data: The command's result.
        :param message: The message that the CLI displays. Defaults to one that is built from the kind, name and
            command, e.g. ``Guardrail redact_card_numbers applied successfully``.
        :returns: The journaled response, with status ``200``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        data = data or {}

        operated = SmarterJournalCliCommands.past_tense().get(str(command), command)

        kind: Optional[str]
        if command == SmarterJournalCliCommands.GET:
            kind = inflect_engine.plural(self.kind)  # type: ignore
            message = message or f"{kind} {operated} successfully"
        elif command == SmarterJournalCliCommands.LOGS:
            kind = self.kind
            message = message or f"{kind} {self.name} successfully retrieved logs"
        elif command == SmarterJournalCliCommands.MANIFEST_EXAMPLE:
            kind = self.kind
            message = message or f"{kind} example manifest successfully generated"
        elif command == SmarterJournalCliCommands.JSON_SCHEMA:
            kind = self.kind
            message = message or f"{kind} JSON Schema successfully generated"
        else:
            kind = self.kind
            message = message or f"{kind} {self.name} {operated} successfully"
        if command == SmarterJournalCliCommands.DESCRIBE and isinstance(data.get(SAMKeys.STATUS.value), dict):
            try:
                data[SAMKeys.STATUS.value]["dependencies"] = self.dependencies_status()
            except (SAMBrokerError, SAMValidationError) as e:
                logger.warning(
                    "could not add the dependencies of %s %s to its status: %s",
                    self.kind,
                    self.name,
                    e,
                )
        retval = self._retval(data=data, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.OK, safe=False
            )

    def json_response_err_readonly(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that would change a read-only resource, and journal it.

        :param command: The command that was refused.
        :returns: The journaled response, with status ``405``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = f"{self.kind} {self.name} is read-only"

        error = self._error_without_exception(SAMBrokerReadOnlyError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.METHOD_NOT_ALLOWED
            )

    def json_response_err_notimplemented(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that the kind does not support, and journal it.

        :param command: The command that was refused.
        :returns: The journaled response, with status ``501``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = f"command not implemented for {self.kind} resources"
        error = self._error_without_exception(SAMBrokerNotImplementedError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.NOT_IMPLEMENTED
            )

    def json_response_err_notready(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that the broker lacks the information to execute, and journal it.

        :param command: The command that was refused.
        :returns: The journaled response, with status ``400``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = f"{self.kind} {self.name} not ready"
        error = self._error_without_exception(SAMBrokerNotReadyError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.BAD_REQUEST
            )

    def json_response_err_notfound(
        self, command: SmarterJournalCliCommands, message: Optional[str] = None
    ) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command for a resource that does not exist, and journal it.

        :param command: The command that was refused.
        :param message: The message that the CLI displays. Defaults to one that names the resource.
        :returns: The journaled response, with status ``404``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = message or f"{self.kind} {self.name} not found"
        error = self._error_without_exception(SAMBrokerNotFoundError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.NOT_FOUND
            )

    def json_response_err(self, command: SmarterJournalCliCommands, e: Exception) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that failed with an unexpected exception, and journal it.

        The error has the structure of every error of the CLI API, including the stack trace, which the CLI can display
        in several formats.

        :param command: The command that failed.
        :param e: The exception that was raised.
        :returns: The journaled response, with status ``500``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        stack_trace = "".join(traceback.format_exception(type(e), e, e.__traceback__))
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonErrorResponse(
                request=request,
                thing=self.thing,
                command=command,
                e=e,
                stack_trace=stack_trace,
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def command_result(self) -> SmarterDictType:
        """
        Return the ``data`` of the response to a command that changed the resource, such as ``apply``.

        It contains only what identifies the resource. Never return :meth:`to_json` to a client, because it includes the
        broker's request, authentication and cache key.

        :returns: The resource's API version, kind and name.
        :raises SAMBrokerInternalError: If the broker has no kind.
        """
        if not self.kind:
            raise SAMBrokerInternalError(f"{self.__class__.__name__} {self.name} has no kind")
        return SAMBrokerCommandResult(apiVersion=self.api_version, kind=self.kind, name=self.name).dump()
