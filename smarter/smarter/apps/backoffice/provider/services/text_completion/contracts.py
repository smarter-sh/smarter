"""Pydantic contracts for the Guardrail service.

The pipeline screens the openai package's own types: a chat completion request's messages
(:data:`~openai.types.chat.ChatCompletionMessageParam`), a response
(:class:`~openai.types.chat.ChatCompletion`), and a tool's result
(:class:`~openai.types.chat.ChatCompletionToolMessageParam`). These are the result types that
the pipeline hands back, which return those same types.
"""

from __future__ import annotations

from enum import Enum
from typing import Union, cast

from openai.types.chat import ChatCompletion, ChatCompletionToolMessageParam
from pydantic import BaseModel, ConfigDict, Field

from smarter.lib.typing import SmarterDictType

from .lib.thread import (
    SmarterThreadMessage,
)

GuardrailPayload = Union[SmarterDictType, list[SmarterDictType]]
"""
What the pipeline scans and changes: a request's messages, a response, or a tool's message, as JSON.

A request's messages are a list, and the others a dictionary. Each has the form of its ``openai`` type, so that a
redaction can be written back to its place.
"""


# ----------------------------------------------------------------------
# Pipeline stage
# ----------------------------------------------------------------------
class GuardrailStage(str, Enum):
    """
    The stage of a prompt at which the guardrail pipeline runs.

    Mirrors :class:`smarter.apps.backoffice.guardrail.models.GuardrailStage`, but named distinctly since a
    :class:`~smarter.apps.backoffice.guardrail.models.Guardrail` row with ``stage=both`` runs on *both* stages, while a
    given pipeline invocation is always exactly one.

    :cvar PRE: The pre-completion request, before it is sent to the LLM provider.
    :cvar POST: The post-completion response, after it comes back from the LLM provider.
    :cvar TOOL: A tool's result, before it is added to the conversation that the LLM reads.
    :cvar DEFINITION: An MCP server's definition of a tool, or its instructions, before the LLM is offered it.
    :cvar ARGUMENTS: The arguments that the LLM chose for a tool call, before the call runs.
    """

    PRE = "pre"
    """Before the request is sent to the LLM."""

    POST = "post"
    """After the LLM's response arrives."""

    TOOL = "tool"
    """Before a tool's result is added to the conversation."""

    DEFINITION = "definition"
    """Before the LLM is offered an MCP server's tool, or its instructions."""

    ARGUMENTS = "arguments"
    """Before a tool call runs with the arguments that the LLM chose."""


# ----------------------------------------------------------------------
# Text extraction — the flattened surface guardrails actually scan
# ----------------------------------------------------------------------
class TextSegment(BaseModel):
    """A single scannable string pulled out of a pre/post payload.

    :ivar path: A JSONPath-like breadcrumb, e.g. ``"[0].content"`` in a request's messages, or
        ``"choices[0].message.content"`` in a response,
        used by ``REDACT``/``TRANSFORM`` actions to know where to write
        results back, and by findings to report where a match occurred.
    :ivar text: The segment's scannable text.
    """

    path: str
    text: str


# ----------------------------------------------------------------------
# Findings / outcomes
# ----------------------------------------------------------------------
class GuardrailMatch(BaseModel):
    """One match of a guardrail within a text segment.

    :ivar start: The index of the match's first character in the segment's text.
    :vartype start: int
    :ivar end: The index after the match's last character.
    :vartype end: int
    :ivar text: The matched text.
    :vartype text: str
    :ivar label: What matched, e.g. the detector ``credit_card``, or the keyword.
    :vartype label: str or None
    """

    start: int
    end: int
    text: str
    label: str | None = None


class GuardrailFinding(BaseModel):
    """What a single guardrail found in a single text segment.

    :ivar guardrail_id: Primary key of the originating
        :class:`~smarter.apps.backoffice.guardrail.models.Guardrail` row.
    :ivar guardrail_name: Name of the originating guardrail.
    :ivar category: The guardrail's category.
    :ivar strategy: The guardrail's strategy.
    :ivar action: The guardrail's action.
    :ivar severity: The guardrail's severity, ``1`` (low) to ``5`` (critical).
    :ivar triggered: Whether the strategy considered this segment a match.
    :ivar confidence: The strategy's confidence score, for the scored strategies
        (``semantic``, ``moderation``, ``llm_judge``), or ``1.0`` for the others.
    :ivar matches: Every match within the segment, for the strategies that locate what they
        match (``regex``, ``keyword``, ``detector``). Empty for the scored strategies, which
        judge the segment as a whole.
    :ivar segment_path: The :attr:`TextSegment.path` of the segment.
    :ivar rationale: A human-readable explanation of the finding.
    """

    guardrail_id: int
    guardrail_name: str
    category: str
    strategy: str
    action: str
    severity: int
    triggered: bool
    confidence: float | None = None
    matches: list[GuardrailMatch] = Field(default_factory=list)
    segment_path: str | None = None
    rationale: str | None = None

    @property
    def matched_text(self) -> str | None:
        """The first match's text, if any."""
        return self.matches[0].text if self.matches else None


class GuardrailOutcome(BaseModel):
    """Result of running one Guardrail row against the full payload.

    :ivar guardrail_id: Primary key of the evaluated guardrail.
    :ivar guardrail_name: Name of the evaluated guardrail.
    :ivar mode: The guardrail's mode, ``enforce`` or ``monitor``.
    :ivar fail_closed: Whether the guardrail blocks when it fails to run.
    :ivar priority: The guardrail's priority; lower runs first.
    :ivar findings: The triggered findings, one per segment that triggered.
    :ivar error: A description of any error raised while evaluating this guardrail, or
        ``None`` if evaluation succeeded.
    :ivar duration_ms: Wall-clock time spent evaluating this guardrail, in milliseconds.
    """

    guardrail_id: int
    guardrail_name: str
    mode: str
    fail_closed: bool = False
    priority: int
    findings: list[GuardrailFinding] = Field(default_factory=list)
    error: str | None = None
    duration_ms: float | None = None

    @property
    def triggered(self) -> bool:
        """Whether any finding for this guardrail triggered."""
        return any(f.triggered for f in self.findings)


class PipelineDisposition(str, Enum):
    """Final verdict the pipeline hands back to the Harness.

    Ordered from least to most severe; see
    :data:`smarter.apps.backoffice.guardrail.services.pipeline._DISPOSITION_PRECEDENCE`
    for how multiple triggered guardrails are folded into one value.

    :cvar ALLOWED: No guardrail triggered, or only guardrails in monitor mode, or with
        action ``LOG``, triggered.
    :cvar FLAGGED: A guardrail triggered with action ``FLAG``.
    :cvar REDACTED: A guardrail triggered with action ``REDACT``.
    :cvar TRANSFORMED: A guardrail triggered with action ``TRANSFORM``.
    :cvar ESCALATED: A guardrail triggered with action ``ESCALATE``.
    :cvar BLOCKED: A guardrail triggered with action ``BLOCK``; the
        request or response was withheld.
    """

    ALLOWED = "allowed"
    """Nothing triggered, or nothing that may change or stop the prompt."""

    FLAGGED = "flagged"
    """The content passes, and is marked for review."""

    REDACTED = "redacted"
    """The content passes, with parts of it removed."""

    TRANSFORMED = "transformed"
    """The content passes, with parts of it rewritten."""

    BLOCKED = "blocked"
    """The content is withheld."""

    ESCALATED = "escalated"
    """The content is referred to a person."""


class PipelineResult(BaseModel):
    """What ``GuardrailPipeline.run_pre``/``run_post`` return to the Harness.

    :ivar stage: Which stage this result is for.
    :ivar disposition: The overall verdict across every guardrail
        evaluated for this call.
    :ivar payload: The (possibly redacted/transformed) payload, as JSON;
        identical to the input payload when ``disposition`` is ``ALLOWED``.
        Read it as its openai type with :meth:`messages`, :meth:`completion`
        or :meth:`tool_message`, as an MCP definition with :meth:`definition`, or as a tool call's
        arguments with :meth:`arguments`.
    :ivar fallback_message: The user-facing message to show when
        ``disposition`` is ``BLOCKED``; ``None`` otherwise.
    :ivar outcomes: The per-guardrail results that produced this
        verdict, in priority order.
    :ivar guardrails_evaluated: The number of guardrails evaluated for
        this call, i.e. ``len(outcomes)``.
    :ivar total_duration_ms: Total wall-clock time spent evaluating all
        guardrails for this call, in milliseconds.
    :ivar request_uid: The caller-supplied request identifier, if any,
        for correlating this result with logs/traces.
    """

    model_config = ConfigDict(extra="allow")

    stage: GuardrailStage
    disposition: PipelineDisposition
    payload: GuardrailPayload
    fallback_message: str | None = None
    outcomes: list[GuardrailOutcome] = Field(default_factory=list)
    guardrails_evaluated: int = 0
    total_duration_ms: float | None = None
    request_uid: str | None = None

    def messages(self) -> list[SmarterThreadMessage]:
        """
        The request's messages, as the input guardrails left them.

        :returns: The messages that :meth:`GuardrailPipeline.run_pre` screened, possibly redacted.
        :raises TypeError: If this is not the result of the pre stage.
        """
        if self.stage != GuardrailStage.PRE or not isinstance(self.payload, list):
            raise TypeError(
                f"PipelineResult.messages() needs the pre stage's result, not the {self.stage.value} stage's."
            )
        messages = cast(list[SmarterThreadMessage], self.payload)
        return messages

    def completion(self) -> ChatCompletion:
        """
        The response, as the output guardrails left it.

        :returns: The chat completion that :meth:`GuardrailPipeline.run_post` screened, possibly redacted.
        :raises TypeError: If this is not the result of the post stage.
        """
        if self.stage != GuardrailStage.POST:
            raise TypeError(
                f"PipelineResult.completion() needs the post stage's result, not the {self.stage.value} stage's."
            )
        completion = ChatCompletion.model_validate(self.payload)
        return completion

    def tool_message(self) -> ChatCompletionToolMessageParam:
        """
        The tool message, as the tool guardrails left it.

        :returns: The message that :meth:`GuardrailPipeline.run_tool` screened, possibly redacted.
        :raises TypeError: If this is not the result of the tool stage.
        """
        if self.stage != GuardrailStage.TOOL or not isinstance(self.payload, dict):
            raise TypeError(
                f"PipelineResult.tool_message() needs the tool stage's result, not the {self.stage.value} stage's."
            )
        message = cast(ChatCompletionToolMessageParam, self.payload)
        return message

    def definition(self) -> SmarterDictType:
        """
        The definition of an MCP server's tool, or its instructions, as the definition guardrails left it.

        :returns: The definition that :meth:`GuardrailPipeline.run_definition` screened, possibly redacted: an
            :class:`mcp.types.Tool` as JSON, or ``{"instructions": ...}``.
        :raises TypeError: If this is not the result of the definition stage.
        """
        if self.stage != GuardrailStage.DEFINITION or not isinstance(self.payload, dict):
            raise TypeError(
                f"PipelineResult.definition() needs the definition stage's result, not the {self.stage.value} stage's."
            )
        return self.payload

    def arguments(self) -> SmarterDictType:
        """
        A tool call's arguments, as the arguments guardrails left them.

        :returns: The arguments that :meth:`GuardrailPipeline.run_arguments` screened, possibly redacted.
        :raises TypeError: If this is not the result of the arguments stage.
        """
        if self.stage != GuardrailStage.ARGUMENTS or not isinstance(self.payload, dict):
            raise TypeError(
                f"PipelineResult.arguments() needs the arguments stage's result, not the {self.stage.value} stage's."
            )
        return self.payload

    @property
    def blocked(self) -> bool:
        """Whether the pipeline blocked this request or response.

        :returns: ``True`` if :attr:`disposition` is
            :attr:`PipelineDisposition.BLOCKED`.
        """
        return self.disposition == PipelineDisposition.BLOCKED

    @property
    def triggered_findings(self) -> list[GuardrailFinding]:
        """Every triggered finding across all evaluated guardrails.

        :returns: The flattened, triggered-only findings from
            :attr:`outcomes`, in outcome order.
        """
        triggered = []
        for outcome in self.outcomes:
            for finding in outcome.findings:
                if finding.triggered:
                    triggered.append(finding)
        return triggered


__all__ = [
    "GuardrailStage",
    "GuardrailPayload",
    "TextSegment",
    "GuardrailMatch",
    "GuardrailFinding",
    "GuardrailOutcome",
    "PipelineDisposition",
    "PipelineResult",
]
