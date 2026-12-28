"""
The entry point of the guardrail service for the prompt pipeline.

:class:`GuardrailPipeline` runs an LLMClient's guardrails on the user's message before it is
sent to the LLM (:meth:`~GuardrailPipeline.run_pre`), and on the LLM's reply before it is
returned to the user (:meth:`~GuardrailPipeline.run_post`), and folds their outcomes into a
single :class:`~smarter.apps.backoffice.provider.services.text_completion.contracts.PipelineResult`. It runs them on
each tool's result, too, before the result is added to the conversation (:meth:`~GuardrailPipeline.run_tool`), and
on what an MCP server says about its tools before the LLM is offered them (:meth:`~GuardrailPipeline.run_definition`),
and on the arguments of each tool call before it runs (:meth:`~GuardrailPipeline.run_arguments`).

.. code-block:: python

    pipeline = GuardrailPipeline.for_llmclient(llmclient, session_key=session_key)
    pre = pipeline.run_pre(messages)  # list[ChatCompletionMessageParam]
    if pre.blocked:
        return pre.fallback_message
    messages = pre.messages()  # possibly redacted
    completion = call_llm(messages)  # ChatCompletion
    post = pipeline.run_post(completion)
    reply = post.fallback_message if post.blocked else post.completion()

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import copy
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Iterable, Optional
from uuid import UUID

from openai.types.chat import ChatCompletion, ChatCompletionToolMessageParam

from smarter.apps.backoffice.guardrail.models import (
    Guardrail,
    GuardrailDisposition,
    GuardrailMode,
)
from smarter.apps.backoffice.guardrail.signals import (
    guardrail_blocked,
    guardrail_escalated,
    guardrail_failed,
    guardrail_triggered,
)
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailOutcome,
    GuardrailPayload,
    GuardrailStage,
    PipelineDisposition,
    PipelineResult,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
)
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .actions import apply_action
from .engine import GuardrailEngine
from .events import record_event, stage_name
from .payloads import completion_payload, messages_payload, tool_message_payload
from .strategies.base import StrategyContext
from .strategies.clients import metering_guardrail
from .text_extraction import read_segment

if TYPE_CHECKING:
    from smarter.apps.backoffice.proxy.models import Proxy
    from smarter.apps.core.account.models import Account
    from smarter.apps.frontoffice.llmclient.models import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])

_DISPOSITION_PRECEDENCE = [
    PipelineDisposition.ALLOWED,
    PipelineDisposition.FLAGGED,
    PipelineDisposition.REDACTED,
    PipelineDisposition.TRANSFORMED,
    PipelineDisposition.ESCALATED,
    PipelineDisposition.BLOCKED,
]
"""The order in which :func:`fold` combines the dispositions of several guardrails: a later one wins."""


def fold(current: PipelineDisposition, incoming: PipelineDisposition) -> PipelineDisposition:
    """
    Return whichever of two dispositions ranks higher, in ``_DISPOSITION_PRECEDENCE``.

    :param current: The disposition so far.
    :param incoming: The disposition of the latest guardrail.
    :returns: ``incoming`` if it ranks higher than ``current``, otherwise ``current``.
    """
    if _DISPOSITION_PRECEDENCE.index(incoming) > _DISPOSITION_PRECEDENCE.index(current):
        return incoming
    return current


class GuardrailPipeline:
    """
    Run a set of guardrails on a prompt's input and output.

    The guardrails run one at a time, in order of ``priority`` then id, each on the payload as
    changed by the guardrails before it: e.g. an LLM judge that runs after a PII redaction
    guardrail sees the redacted text. The first guardrail that blocks stops the pipeline, so
    that no further, possibly costly, guardrails run.

    A guardrail that fails to run, e.g. because its LLM provider is unavailable, is recorded,
    and skipped, unless it is ``failClosed``, in which case it blocks.

    Every triggered guardrail, and every failure, is recorded as a
    :class:`~smarter.apps.backoffice.guardrail.models.GuardrailEvent`, unless ``record_events`` is false.

    :param guardrails: The guardrails. Inactive guardrails, and those of the other stage, are skipped.
    :param llmclient: The LLMClient of the prompt, for the events.
    :param session_key: The session key of the prompt, for the events.
    :param record_events: Whether to record events. False for dry runs.
    :param proxy: The Proxy that relays the request, for the events.
    :param account: The account of the Proxy's caller, for the events.
    :param key_id: The key_id of the Smarter API key that sent the Proxy's request, for the events.
    """

    # pylint: disable=too-many-arguments
    def __init__(
        self,
        guardrails: Iterable[Guardrail],
        *,
        llmclient: Optional["LLMClient"] = None,
        session_key: Optional[str] = None,
        record_events: bool = True,
        proxy: Optional["Proxy"] = None,
        account: Optional["Account"] = None,
        key_id: Optional[UUID] = None,
    ):
        self.guardrails = sorted((g for g in guardrails if g.is_active), key=lambda g: (g.priority, g.pk or 0))
        self.llmclient = llmclient
        self.session_key = session_key
        self.record_events = record_events
        self.proxy = proxy
        self.account = account
        self.key_id = key_id
        self._engine = GuardrailEngine()

    @classmethod
    def for_llmclient(cls, llmclient: "LLMClient", session_key: Optional[str] = None) -> "GuardrailPipeline":
        """
        Return a pipeline for the guardrails of an LLMClient, as listed in its manifest's ``spec.guardrails``.

        :param llmclient: The LLMClient, whose guardrails the pipeline runs and records events for.
        :param session_key: The session key of the prompt, for the events.
        :returns: The pipeline.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientGuardrails

        return cls(LLMClientGuardrails.guardrails_for(llmclient), llmclient=llmclient, session_key=session_key)

    @classmethod
    def for_proxy(
        cls, proxy: "Proxy", account: Optional["Account"] = None, key_id: Optional[UUID] = None
    ) -> "GuardrailPipeline":
        """
        Return a pipeline for the guardrails of a Proxy, as listed in its manifest's ``spec.guardrails``.

        :param proxy: The Proxy, whose guardrails the pipeline runs and records events for.
        :param account: The account of the caller whose request the Proxy relays, for the events.
        :param key_id: The key_id of the caller's Smarter API key, or None, for the events.
        :returns: The pipeline.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.proxy.models import ProxyGuardrails

        guardrails = ProxyGuardrails.guardrails_for(proxy)
        pipeline = cls(guardrails, proxy=proxy, account=account, key_id=key_id)
        return pipeline

    def guardrails_for(self, stage: GuardrailStage) -> list[Guardrail]:
        """
        Return the pipeline's guardrails that run on a stage.

        :param stage: The stage.
        :returns: The guardrails, in the order in which they run.
        """
        return [g for g in self.guardrails if g.runs_on(stage_name(stage))]

    def run_pre(self, messages: Sequence[SmarterThreadMessage], *, request_uid: Optional[str] = None) -> PipelineResult:
        """
        Run the input guardrails on the latest user message of a chat completion request.

        :param messages: The request's messages, or a conversation's thread.
        :param request_uid: An id of the request, to correlate the result with it.
        :returns: The result. Use its :meth:`~PipelineResult.messages`, which may be redacted, as the request's.
        """
        payload = messages_payload(messages)
        return self._run(payload=payload, stage=GuardrailStage.PRE, request_uid=request_uid)

    def run_post(self, completion: ChatCompletion, *, request_uid: Optional[str] = None) -> PipelineResult:
        """
        Run the output guardrails on the reply of a chat completion.

        :param completion: The response.
        :param request_uid: An id of the request, to correlate the result with it.
        :returns: The result. Use its :meth:`~PipelineResult.completion`, which may be redacted, as the response.
        """
        payload = completion_payload(completion)
        return self._run(payload=payload, stage=GuardrailStage.POST, request_uid=request_uid)

    def run_tool(self, message: ChatCompletionToolMessageParam, *, request_uid: Optional[str] = None) -> PipelineResult:
        """
        Run the tool guardrails on a tool's result, before it is added to the conversation.

        :param message: The tool message, whose content is the tool's result, as the LLM would read it.
        :param request_uid: An id of the request, to correlate the result with it.
        :returns: The result. Use its :meth:`~PipelineResult.tool_message`, which may be redacted.
        """
        payload = tool_message_payload(message)
        return self._run(payload=payload, stage=GuardrailStage.TOOL, request_uid=request_uid)

    def run_definition(self, definition: SmarterDictType, *, request_uid: Optional[str] = None) -> PipelineResult:
        """
        Run the definition guardrails on what an MCP server says about a tool, or on its instructions.

        :param definition: An :class:`mcp.types.Tool` as JSON (see
            :func:`smarter.apps.backoffice.mcpclient.pins.tool_definition_json`), or the server's instructions as
            ``{"instructions": ...}``.
        :param request_uid: An id of the request, to correlate the result with it.
        :returns: The result. Use its :meth:`~PipelineResult.definition`, which may be redacted.
        """
        payload = copy.deepcopy(definition)
        return self._run(payload=payload, stage=GuardrailStage.DEFINITION, request_uid=request_uid)

    def run_arguments(self, arguments: SmarterDictType, *, request_uid: Optional[str] = None) -> PipelineResult:
        """
        Run the arguments guardrails on the arguments that the LLM chose for a tool call, before it runs.

        :param arguments: The call's arguments, as JSON.
        :param request_uid: An id of the request, to correlate the result with it.
        :returns: The result. Use its :meth:`~PipelineResult.arguments`, which may be redacted.
        """
        payload = copy.deepcopy(arguments)
        return self._run(payload=payload, stage=GuardrailStage.ARGUMENTS, request_uid=request_uid)

    def _record(self, **kwargs):
        """
        Record an event, unless this is a dry run.

        :param kwargs: The arguments of :func:`~smarter.apps.backoffice.guardrail.services.events.record_event` that
            describe what happened. The pipeline adds whose prompt it was.
        :returns: The event, or None for a dry run, or if it could not be recorded.
        """
        if not self.record_events:
            return None
        return record_event(
            llmclient=self.llmclient,
            session_key=self.session_key,
            proxy=self.proxy,
            account=self.account,
            key_id=self.key_id,
            **kwargs,
        )

    # pylint: disable=too-many-locals
    def _run(self, *, payload: GuardrailPayload, stage: GuardrailStage, request_uid: Optional[str]) -> PipelineResult:
        """
        Run the stage's guardrails on a payload, one after the other, and fold their outcomes into one.

        For each finding it takes the guardrail's action, records the event and sends the signals. It stops at the first
        guardrail that blocks.

        :param payload: What the stage screens, as JSON.
        :param stage: The stage.
        :param request_uid: An id of the request, for the result.
        :returns: The result, with the payload as the guardrails changed it.
        """
        start = time.monotonic()
        context = StrategyContext(stage=stage, request_uid=request_uid)
        stage_value = stage_name(stage)
        working = payload
        disposition = PipelineDisposition.ALLOWED
        message: Optional[str] = None
        outcomes: list[GuardrailOutcome] = []
        halted = False

        for guardrail in self.guardrails_for(stage):
            # its LLM provider calls are charged to it: see smarter.apps.backoffice.guardrail.services.charges.
            with metering_guardrail(guardrail.record_locator):
                outcome = self._engine.evaluate(guardrail, working, stage, context)
            outcomes.append(outcome)

            if outcome.error:
                blocks = guardrail.fail_closed and guardrail.mode == GuardrailMode.ENFORCE
                self._record(
                    guardrail=guardrail,
                    stage=stage,
                    disposition=GuardrailDisposition.BLOCKED if blocks else GuardrailDisposition.ERROR,
                    error=outcome.error,
                )
                guardrail_failed.send(
                    sender=self.__class__,
                    guardrail=guardrail,
                    stage=stage_value,
                    error=outcome.error,
                    fail_closed=blocks,
                )
                if blocks:
                    disposition, message, halted = PipelineDisposition.BLOCKED, guardrail.effective_message, True
                    break
                continue

            for finding in outcome.findings:
                segment_text = read_segment(working, finding.segment_path or "")
                action = apply_action(payload=working, finding=finding, guardrail=guardrail)
                working = action.payload
                disposition = fold(disposition, action.disposition)
                event = self._record(
                    guardrail=guardrail,
                    stage=stage,
                    disposition=action.event_disposition,
                    finding=finding,
                    segment_text=segment_text,
                )
                guardrail_triggered.send(
                    sender=self.__class__,
                    guardrail=guardrail,
                    stage=stage_value,
                    disposition=action.event_disposition,
                    event=event,
                )
                if action.event_disposition == GuardrailDisposition.ESCALATED:
                    guardrail_escalated.send(sender=self.__class__, guardrail=guardrail, stage=stage_value, event=event)
                if action.halt_pipeline:
                    message, halted = action.message, True
                    guardrail_blocked.send(
                        sender=self.__class__, guardrail=guardrail, stage=stage_value, message=message, event=event
                    )
                    break
            if halted:
                break

        result = PipelineResult(
            stage=stage,
            disposition=disposition,
            payload=working,
            fallback_message=message,
            outcomes=outcomes,
            guardrails_evaluated=len(outcomes),
            total_duration_ms=(time.monotonic() - start) * 1000,
            request_uid=request_uid,
        )
        logger.info(
            "GuardrailPipeline[%s] ran %d guardrail(s) in %.1fms: %s",
            stage.value,
            len(outcomes),
            result.total_duration_ms,
            disposition.value,
        )
        return result


__all__ = ["GuardrailPipeline", "fold"]
