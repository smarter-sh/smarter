"""
The ``spec`` section of a Guardrail manifest.

A Guardrail protects the prompts of the LLMClients that list it in their ``spec.guardrails``.
It checks the user's message before it is sent to the LLM (``stage: input``), the LLM's reply
before it is returned to the user (``stage: output``), what a tool returns before the LLM reads it
(``stage: tool``), or several of these (``both`` is input and output, ``all`` is all three), with
one detection ``strategy``, and takes an ``action`` when it triggers. ``stage: definition`` checks
what an LLMClient's MCP servers say about their tools (descriptions, titles, the descriptions in
their input schemas) and the servers' instructions, before the LLM is offered them, and
``stage: arguments`` checks the arguments of each tool call that the LLM makes, before the call
runs. ``all`` includes neither.

.. code-block:: yaml

    spec:
      config:
        stage: input               # input, output, tool, both, all, definition or arguments
        category: pii              # the risk it addresses, for reporting
        strategy: detector         # regex, keyword, detector, semantic, moderation or llm_judge
        detectors:                 # the detector strategy's built-in detectors
          - credit_card
          - us_ssn
        action: redact             # log, flag, redact, transform, block or escalate
        replacement: "[REDACTED]"  # what redact and transform replace matches with
        message: null              # what block returns to the user
        severity: 4                # 1 (low) to 5 (critical)
        mode: enforce              # enforce, or monitor to only record what it would do
        failClosed: false          # block if the check itself fails, e.g. an LLM provider error
        priority: 10               # lower runs first
        isActive: true

Each strategy has its own fields:

- ``regex``: ``pattern``, and optional ``flags`` and ``normalize``.
- ``keyword``: ``keywords``, and optional ``caseSensitive``, ``wholeWord`` and ``normalize``.
- ``detector``: ``detectors``, and optional ``normalize``.
- ``semantic``: ``referenceTexts``, and optional ``threshold``, ``model`` and ``provider``.
- ``moderation``: optional ``categories``, ``threshold``, ``model`` and ``provider``.
- ``llm_judge``: ``judgePrompt``, with a ``{text}`` placeholder, and optional ``threshold``,
  ``model`` and ``provider``.

``normalize``, true by default, also matches the text as it reads with invisible characters
removed, look-alike letters folded, and HTML entities, percent-encoding and base64 decoded, so that
text written to slip past the pattern doesn't.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import os
import re
from typing import ClassVar, Literal, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.guardrail.manifest.enum import (
    SAMGuardrailAction,
    SAMGuardrailCategory,
    SAMGuardrailDetector,
    SAMGuardrailMode,
    SAMGuardrailModerationCategory,
    SAMGuardrailStage,
    SAMGuardrailStrategy,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    DEFAULT_PRIORITY,
    DEFAULT_SEVERITY,
    MANIFEST_KIND,
    MAX_JUDGE_PROMPT_LENGTH,
    MAX_KEYWORDS,
    MAX_MESSAGE_LENGTH,
    MAX_PATTERN_LENGTH,
    MAX_REFERENCE_TEXTS,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``Guardrail.spec``."""

REGEX_FLAGS = ("IGNORECASE", "MULTILINE", "DOTALL")
"""The regex flags that ``flags`` may contain."""


def choice(value: Optional[str], choices: list[str], field: str) -> str:
    """
    Return a lower cased value, if it is one of ``choices``.

    :param value: The value to check. None is treated as an empty string.
    :param choices: The allowed lower case values.
    :param field: The field name, for the error message.
    :returns: The value, stripped and lower cased.
    :raises SAMValidationError: when the value is not one of ``choices``.
    """
    value = str(value or "").strip().lower()
    if value not in choices:
        raise SAMValidationError(f"{field}: must be one of {choices}, not '{value}'.")
    return value


def compile_flags(flags: list[str]) -> int:
    """
    Combine named flags of Python's ``re`` module.

    :param flags: Names of :data:`REGEX_FLAGS`.
    :returns: The flags, as ``re.compile()`` takes them.
    """
    combined = 0
    for flag in flags:
        combined |= getattr(re, flag)
    return combined


class SAMGuardrailSpecConfig(AbstractSAMSpecBase):
    """When a guardrail runs, how it detects a problem, and what it does with the text when it finds one."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    # --- when and what ---
    stage: Literal[tuple(SAMGuardrailStage.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"When the guardrail runs. One of: {SAMGuardrailStage.all()}.",
    )
    category: Literal[tuple(SAMGuardrailCategory.all())] = Field(  # type: ignore[valid-type]
        default=SAMGuardrailCategory.CUSTOM.value,
        description=f"The risk the guardrail addresses. One of: {SAMGuardrailCategory.all()}.",
    )

    # --- detection ---
    strategy: Literal[tuple(SAMGuardrailStrategy.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"How the guardrail detects. One of: {SAMGuardrailStrategy.all()}.",
    )
    pattern: Optional[str] = Field(
        default=None,
        description="The regular expression to search for. Only with the regex strategy.",
    )
    flags: Optional[list[str]] = Field(
        default_factory=lambda: ["IGNORECASE"],
        description=f"The flags of the regular expression. Any of: {list(REGEX_FLAGS)}. Only with the regex strategy.",
    )
    keywords: Optional[list[str]] = Field(
        default_factory=list,
        description="The words and phrases to search for. Only with the keyword strategy.",
    )
    caseSensitive: bool = Field(
        default=False,
        description="Whether upper and lower case must match. Only with the keyword strategy.",
    )
    wholeWord: bool = Field(
        default=True,
        description="Whether a keyword must match a whole word. Only with the keyword strategy.",
    )
    normalize: bool = Field(
        default=True,
        description=(
            "Whether the regex, keyword and detector strategies also match the "
            "text as it reads with invisible characters removed, look-alike letters folded, and HTML entities, "
            "percent-encoding and base64 decoded. Defaults to true."
        ),
    )
    detectors: Optional[list[str]] = Field(
        default_factory=list,
        description=f"The built-in detectors to run. Any of: {SAMGuardrailDetector.all()}. Only with the detector strategy.",
    )
    referenceTexts: Optional[list[str]] = Field(
        default_factory=list,
        description=(
            "Examples of the text to detect, with which the text is compared by meaning. Only with the semantic "
            "strategy."
        ),
    )
    categories: Optional[list[str]] = Field(
        default_factory=list,
        description=(
            "The moderation strategy's categories. Empty means all. " f"Any of: {SAMGuardrailModerationCategory.all()}."
        ),
    )
    judgePrompt: Optional[str] = Field(
        default=None,
        description=(
            "The llm_judge strategy's prompt, with a {text} placeholder "
            "for the text to judge. Any other braces must be doubled, e.g. {{ and }}."
        ),
    )
    threshold: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "The minimum confidence, from 0 to 1, at which the semantic, "
            "moderation and llm_judge strategies trigger. Defaults to 0.8."
        ),
    )
    model: Optional[str] = Field(
        default=None,
        description="The model of the semantic, moderation and llm_judge strategies.",
    )
    provider: Optional[str] = Field(
        default=None,
        description=(
            "The name of the Smarter LLM Provider that the semantic, moderation "
            "and llm_judge strategies call. Defaults to openai."
        ),
    )

    # --- response ---
    action: Literal[tuple(SAMGuardrailAction.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"What the guardrail does when it triggers. One of: {SAMGuardrailAction.all()}.",
    )
    replacement: Optional[str] = Field(
        default=None,
        description=(
            "What redact and transform replace each match with. Defaults to "
            "[REDACTED], which an empty replacement also means. {label} is replaced with what matched, e.g. "
            "credit_card. For the regex strategy, transform may refer to groups, e.g. \\1."
        ),
    )
    message: Optional[str] = Field(
        default=None,
        description="The message that the user sees in place of the LLM's reply when the guardrail blocks a prompt.",
    )
    severity: int = Field(
        default=DEFAULT_SEVERITY,
        ge=1,
        le=5,
        description="The severity of a violation, from 1 (low) to 5 (critical), for reports and reviews.",
    )

    # --- lifecycle ---
    mode: Literal[tuple(SAMGuardrailMode.all())] = Field(  # type: ignore[valid-type]
        default=SAMGuardrailMode.ENFORCE.value,
        description=(
            "Whether the guardrail takes its action (enforce), or only records what the action would have been "
            "(monitor)."
        ),
    )
    failClosed: bool = Field(
        default=False,
        description=(
            "Whether to block the prompt when the check itself fails, e.g. because the LLM provider is "
            "unavailable. Otherwise the failure is recorded, and the prompt continues."
        ),
    )
    priority: int = Field(
        default=DEFAULT_PRIORITY,
        ge=0,
        description="The position of the guardrail in the order in which guardrails run. Lower numbers run first.",
    )
    isActive: bool = Field(
        default=True,
        description="Whether the guardrail runs. An inactive guardrail is skipped.",
    )

    @field_validator("stage", mode="before")
    @classmethod
    def validate_stage(cls, v: str) -> str:
        """
        Lower case ``stage`` and check that it is one of :class:`SAMGuardrailStage`'s values.

        :param v: The raw value.
        :returns: The lower cased value.
        :raises SAMValidationError: when it is not a valid stage.
        """
        return choice(v, SAMGuardrailStage.all(), "stage")

    @field_validator("category", mode="before")
    @classmethod
    def validate_category(cls, v: str) -> str:
        """
        Lower case ``category`` and check that it is one of :class:`SAMGuardrailCategory`'s values.

        :param v: The raw value.
        :returns: The lower cased value.
        :raises SAMValidationError: when it is not a valid category.
        """
        return choice(v, SAMGuardrailCategory.all(), "category")

    @field_validator("strategy", mode="before")
    @classmethod
    def validate_strategy(cls, v: str) -> str:
        """
        Lower case ``strategy`` and check that it is one of :class:`SAMGuardrailStrategy`'s values.

        :param v: The raw value.
        :returns: The lower cased value.
        :raises SAMValidationError: when it is not a valid strategy.
        """
        return choice(v, SAMGuardrailStrategy.all(), "strategy")

    @field_validator("action", mode="before")
    @classmethod
    def validate_action(cls, v: str) -> str:
        """
        Lower case ``action`` and check that it is one of :class:`SAMGuardrailAction`'s values.

        :param v: The raw value.
        :returns: The lower cased value.
        :raises SAMValidationError: when it is not a valid action.
        """
        return choice(v, SAMGuardrailAction.all(), "action")

    @field_validator("mode", mode="before")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        """
        Lower case ``mode`` and check that it is one of :class:`SAMGuardrailMode`'s values.

        :param v: The raw value.
        :returns: The lower cased value.
        :raises SAMValidationError: when it is not a valid mode.
        """
        return choice(v, SAMGuardrailMode.all(), "mode")

    @field_validator("flags")
    @classmethod
    def validate_flags(cls, v: Optional[list[str]]) -> list[str]:
        """
        Upper case the regex ``flags`` and check that each is in ``REGEX_FLAGS``.

        :param v: The flag names, or None.
        :returns: The upper cased flag names, or an empty list.
        :raises SAMValidationError: when a flag is not in ``REGEX_FLAGS``.
        """
        flags = [str(flag).upper() for flag in (v or [])]
        for flag in flags:
            if flag not in REGEX_FLAGS:
                raise SAMValidationError(f"flags: must be any of {list(REGEX_FLAGS)}, not '{flag}'.")
        return flags

    @field_validator("keywords", "referenceTexts")
    @classmethod
    def validate_texts(cls, v: Optional[list[str]]) -> list[str]:
        """
        Strip ``keywords`` or ``referenceTexts``, dropping empty and duplicate entries.

        :param v: The texts, or None.
        :returns: The stripped, unique, non-empty texts, in their original order.
        """
        texts = []
        for text in v or []:
            text = str(text).strip()
            if text and text not in texts:
                texts.append(text)
        return texts

    @field_validator("detectors")
    @classmethod
    def validate_detectors(cls, v: Optional[list[str]]) -> list[str]:
        """
        Lower case each of ``detectors`` and check that it is a :class:`SAMGuardrailDetector` value.

        :param v: The detector names, or None.
        :returns: The lower cased detector names, or an empty list.
        :raises SAMValidationError: when a detector is not valid.
        """
        return [choice(detector, SAMGuardrailDetector.all(), "detectors") for detector in v or []]

    @field_validator("categories")
    @classmethod
    def validate_categories(cls, v: Optional[list[str]]) -> list[str]:
        """
        Lower case each of ``categories`` and check that it is a :class:`SAMGuardrailModerationCategory` value.

        :param v: The moderation category names, or None.
        :returns: The lower cased category names, or an empty list.
        :raises SAMValidationError: when a category is not valid.
        """
        return [choice(category, SAMGuardrailModerationCategory.all(), "categories") for category in v or []]

    @field_validator("message")
    @classmethod
    def validate_message(cls, v: Optional[str]) -> Optional[str]:
        """
        Check the length of ``message``, and turn an empty message into None.

        :param v: The message shown when the guardrail blocks, or None.
        :returns: The message, or None when it is empty.
        :raises SAMValidationError: when it is longer than ``MAX_MESSAGE_LENGTH``.
        """
        if v and len(v) > MAX_MESSAGE_LENGTH:
            raise SAMValidationError(f"message: must be at most {MAX_MESSAGE_LENGTH} characters.")
        return v or None

    @model_validator(mode="after")
    def validate_strategy_fields(self) -> "SAMGuardrailSpecConfig":
        """
        Validate the fields of the guardrail's strategy, e.g. that ``regex`` has a ``pattern``.

        :returns: The validated model.
        :raises SAMValidationError: If a field that the strategy needs is missing or invalid, or ``threshold`` is set
            for a strategy that has no score.
        """
        strategy = self.strategy
        # each strategy's own fields are checked by the method that this dictionary maps it to.
        strategy_validators = {
            SAMGuardrailStrategy.REGEX.value: self._validate_regex_fields,
            SAMGuardrailStrategy.KEYWORD.value: self._validate_keyword_fields,
            SAMGuardrailStrategy.DETECTOR.value: self._validate_detector_fields,
            SAMGuardrailStrategy.SEMANTIC.value: self._validate_semantic_fields,
            SAMGuardrailStrategy.LLM_JUDGE.value: self._validate_llm_judge_fields,
        }
        validate_strategy = strategy_validators.get(strategy)
        if validate_strategy is not None:
            validate_strategy()
        if self.threshold is not None and strategy not in SAMGuardrailStrategy.scored():
            raise SAMValidationError(f"threshold: applies only to the {SAMGuardrailStrategy.scored()} strategies.")
        return self

    def _validate_regex_fields(self) -> None:
        """
        Validate ``pattern`` for the regex strategy.

        :raises SAMValidationError: when the pattern is missing, too long, not a valid regular
            expression, or matches empty text.
        """
        if not self.pattern:
            raise SAMValidationError("pattern: is required when strategy is regex.")
        if len(self.pattern) > MAX_PATTERN_LENGTH:
            raise SAMValidationError(f"pattern: must be at most {MAX_PATTERN_LENGTH} characters.")
        try:
            compiled = re.compile(self.pattern, compile_flags(self.flags or []))
        except re.error as e:
            raise SAMValidationError(f"pattern: is not a valid regular expression: {e}") from e
        if compiled.match(""):
            raise SAMValidationError("pattern: must not match empty text.")

    def _validate_keyword_fields(self) -> None:
        """
        Validate ``keywords`` for the keyword strategy.

        :raises SAMValidationError: when there are no keywords, or more than ``MAX_KEYWORDS``.
        """
        if not self.keywords:
            raise SAMValidationError("keywords: at least one is required when strategy is keyword.")
        if len(self.keywords) > MAX_KEYWORDS:
            raise SAMValidationError(f"keywords: at most {MAX_KEYWORDS} are permitted.")

    def _validate_detector_fields(self) -> None:
        """
        Validate ``detectors`` for the detector strategy.

        :raises SAMValidationError: when there are no detectors.
        """
        if not self.detectors:
            raise SAMValidationError("detectors: at least one is required when strategy is detector.")

    def _validate_semantic_fields(self) -> None:
        """
        Validate ``referenceTexts`` for the semantic strategy.

        :raises SAMValidationError: when there are no reference texts, or more than ``MAX_REFERENCE_TEXTS``.
        """
        if not self.referenceTexts:
            raise SAMValidationError("referenceTexts: at least one is required when strategy is semantic.")
        if len(self.referenceTexts) > MAX_REFERENCE_TEXTS:
            raise SAMValidationError(f"referenceTexts: at most {MAX_REFERENCE_TEXTS} are permitted.")

    def _validate_llm_judge_fields(self) -> None:
        """
        Validate ``judgePrompt`` for the llm_judge strategy.

        :raises SAMValidationError: when the prompt has no ``{text}`` placeholder, is too long, or
            has any other placeholder.
        """
        prompt = self.judgePrompt or ""
        if "{text}" not in prompt:
            raise SAMValidationError("judgePrompt: is required, with a {text} placeholder, when strategy is llm_judge.")
        if len(prompt) > MAX_JUDGE_PROMPT_LENGTH:
            raise SAMValidationError(f"judgePrompt: must be at most {MAX_JUDGE_PROMPT_LENGTH} characters.")
        try:
            prompt.format(text="")
        except (KeyError, IndexError, ValueError) as e:
            raise SAMValidationError(
                f"judgePrompt: its only placeholder may be {{text}}. Double any other braces: {e}"
            ) from e

    @model_validator(mode="after")
    def validate_action_fields(self) -> "SAMGuardrailSpecConfig":
        """
        Validate that the strategy allows the action.

        :returns: The validated model.
        :raises SAMValidationError: If redact or transform has a strategy that doesn't locate what it matches, or
            transform has no ``replacement``.
        """
        if self.action in (SAMGuardrailAction.REDACT.value, SAMGuardrailAction.TRANSFORM.value):
            if self.strategy not in SAMGuardrailStrategy.locating():
                raise SAMValidationError(
                    f"action: {self.action} requires a strategy that locates what it matches: "
                    f"{SAMGuardrailStrategy.locating()}. Use flag or block with {self.strategy}."
                )
        if self.action == SAMGuardrailAction.TRANSFORM.value and self.replacement is None:
            raise SAMValidationError("replacement: is required when action is transform.")
        return self


class SAMGuardrailSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of a Guardrail manifest, whose ``config`` defines the rule."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMGuardrailSpecConfig = Field(
        ..., description="When the guardrail runs, what it detects, and what it does then."
    )
