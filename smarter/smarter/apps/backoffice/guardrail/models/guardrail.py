"""
Guardrail models.

- :class:`Guardrail`: a protection of LLM prompts, configured by a Guardrail manifest.
- :class:`GuardrailEvent`: a record of a guardrail that triggered, or failed to run, for
  review and reporting.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from django.conf import settings
from django.db import models

from smarter.apps.backoffice.guardrail.manifest.models.guardrail.const import (
    DEFAULT_MESSAGE,
    DEFAULT_PRIORITY,
    DEFAULT_REPLACEMENT,
    DEFAULT_SEVERITY,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
)
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])


class GuardrailStage(models.TextChoices):
    """When a guardrail runs."""

    INPUT = "input", "Input (the user's message)"
    OUTPUT = "output", "Output (the LLM's reply)"
    TOOL = "tool", "Tool (what a tool returns)"
    BOTH = "both", "Input & Output"
    ALL = "all", "Input, Output & Tool"
    DEFINITION = "definition", "Definition (an MCP server's tools and instructions)"
    ARGUMENTS = "arguments", "Arguments (a tool call's arguments)"


class GuardrailCategory(models.TextChoices):
    """The risk that a guardrail addresses."""

    PII = "pii", "PII / Personal Data"
    SECRETS = "secrets", "Secrets / Credentials"
    PROMPT_INJECTION = "prompt_injection", "Prompt Injection"
    JAILBREAK = "jailbreak", "Jailbreak"
    TOXICITY = "toxicity", "Toxicity / Harassment"
    SELF_HARM = "self_harm", "Self-harm"
    HALLUCINATION = "hallucination", "Hallucination / Factuality"
    OFF_TOPIC = "off_topic", "Off-topic / Scope"
    COMPLIANCE = "compliance", "Regulatory / Compliance"
    FORMATTING = "formatting", "Formatting"
    CUSTOM = "custom", "Custom"


class GuardrailStrategy(models.TextChoices):
    """How a guardrail detects what it guards against."""

    REGEX = "regex", "Regular Expression"
    KEYWORD = "keyword", "Keyword List"
    DETECTOR = "detector", "Built-in Detectors"
    SEMANTIC = "semantic", "Semantic Similarity"
    MODERATION = "moderation", "Moderation Model"
    LLM_JUDGE = "llm_judge", "LLM-as-Judge"


class GuardrailAction(models.TextChoices):
    """What a guardrail does when it triggers."""

    LOG = "log", "Log"
    FLAG = "flag", "Flag for Review"
    REDACT = "redact", "Redact & Continue"
    TRANSFORM = "transform", "Transform & Continue"
    BLOCK = "block", "Block"
    ESCALATE = "escalate", "Escalate to Human Review"


class GuardrailMode(models.TextChoices):
    """Whether a guardrail acts, or only records what it would do."""

    ENFORCE = "enforce", "Enforce"
    MONITOR = "monitor", "Monitor"


class GuardrailDisposition(models.TextChoices):
    """What a guardrail did, as recorded in a :class:`GuardrailEvent`."""

    LOGGED = "logged", "Logged"
    FLAGGED = "flagged", "Flagged"
    REDACTED = "redacted", "Redacted"
    TRANSFORMED = "transformed", "Transformed"
    BLOCKED = "blocked", "Blocked"
    ESCALATED = "escalated", "Escalated"
    MONITORED = "monitored", "Monitored (would have acted)"
    ERROR = "error", "Error"


AWAITING_REVIEW = (GuardrailDisposition.FLAGGED, GuardrailDisposition.ESCALATED)
"""The dispositions of events that await review, and are kept until they are reviewed."""


def awaiting_review() -> models.Q:
    """The condition of the :class:`GuardrailEvent` rows that await review: flagged or escalated, and not reviewed."""
    retval = models.Q(disposition__in=AWAITING_REVIEW, reviewed=False)
    return retval


class Guardrail(MetaDataWithOwnershipModel):
    """
    A guardrail: a protection of LLM prompts.

    The fields are set by the Guardrail manifest's ``spec.config``. ``config`` holds the
    fields of the guardrail's strategy, with their manifest names, e.g. ``keywords``,
    ``detectors`` and ``judgePrompt``.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Guardrails"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="guardrail_guardrail_unique"),
        ]

    # --- when and what ---
    stage = models.CharField(max_length=16, choices=GuardrailStage)
    category = models.CharField(max_length=32, choices=GuardrailCategory, default=GuardrailCategory.CUSTOM)

    # --- detection ---
    strategy = models.CharField(max_length=16, choices=GuardrailStrategy)
    pattern = models.TextField(blank=True, null=True, help_text="The regex strategy's regular expression.")
    config = models.JSONField(
        default=dict,
        blank=True,
        null=True,
        help_text="The strategy's other fields: flags, keywords, detectors, referenceTexts, categories, judgePrompt, etc.",
    )
    threshold = models.FloatField(
        null=True,
        blank=True,
        help_text="The minimum confidence at which the semantic, moderation and llm_judge strategies trigger.",
    )

    # --- response ---
    action = models.CharField(max_length=16, choices=GuardrailAction)
    replacement = models.TextField(
        blank=True, null=True, help_text="What redact and transform replace each match with."
    )
    message = models.TextField(blank=True, null=True, help_text="What block returns to the user.")
    severity = models.PositiveSmallIntegerField(default=DEFAULT_SEVERITY, help_text="1 (low) to 5 (critical).")

    # --- lifecycle ---
    mode = models.CharField(max_length=16, choices=GuardrailMode, default=GuardrailMode.ENFORCE)
    fail_closed = models.BooleanField(
        default=False, help_text="Block if the check itself fails, e.g. because the LLM provider is unavailable."
    )
    priority = models.PositiveSmallIntegerField(
        default=DEFAULT_PRIORITY, help_text="The order in which guardrails run; lower runs first."
    )
    is_active = models.BooleanField(default=True)

    @property
    def settings(self) -> SmarterDictType:
        """The strategy's fields, from ``config``."""
        return self.config if isinstance(self.config, dict) else {}

    @property
    def effective_replacement(self) -> str:
        """What redact and transform replace each match with."""
        return DEFAULT_REPLACEMENT if self.replacement is None else self.replacement

    @property
    def effective_message(self) -> str:
        """What block returns to the user."""
        return self.message or DEFAULT_MESSAGE

    def runs_on(self, stage: str) -> bool:
        """
        Return whether the guardrail runs on a stage.

        ``all`` covers what the LLM reads in a conversation: input, output and tool. It doesn't cover the definitions
        of the tools that the LLM is offered, nor the arguments of the tool calls that it makes: a guardrail screens
        those only if its stage is ``definition`` or ``arguments``. A guardrail written for messages, e.g. one that
        redacts PII, would otherwise start rewriting tool descriptions and tool calls without its owner choosing to,
        and an LLM judge would be called for each of them.

        :param stage: input, output, tool, definition or arguments.
        :returns: True if the guardrail's stage is ``stage``, or ``all`` and ``stage`` is input, output or tool, or
            ``both`` and ``stage`` is input or output.
        """
        if self.stage == stage:
            return True
        is_conversation = stage in (GuardrailStage.INPUT, GuardrailStage.OUTPUT, GuardrailStage.TOOL)
        if self.stage == GuardrailStage.ALL and is_conversation:
            return True
        is_message = stage in (GuardrailStage.INPUT, GuardrailStage.OUTPUT)
        if self.stage == GuardrailStage.BOTH and is_message:
            return True
        return False


class GuardrailEvent(TimestampedModel):
    """
    A guardrail that triggered, or failed to run, on a prompt.

    The prompt is an LLMClient's (``llmclient`` and ``session_key``), or a request that a Proxy relayed
    (``proxy``, and the caller's ``account`` and API key's ``key_id``).

    Events are the audit trail of guardrails: flagged and escalated events await review in the
    Smarter admin. For the pii and secrets categories, ``excerpt`` is masked, so that the
    event does not store the personal data or secret that the guardrail detected.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Guardrail Events"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["disposition", "reviewed"])]

    guardrail = models.ForeignKey(Guardrail, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    guardrail_name = models.CharField(max_length=255, help_text="The guardrail's name, in case it is deleted.")
    llmclient = models.ForeignKey(
        "llmclient.LLMClient",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guardrail_events",
    )
    session_key = models.CharField(max_length=255, blank=True, null=True, help_text="The prompt's session key.")
    proxy = models.ForeignKey(
        "proxy.Proxy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guardrail_events",
        help_text="The Proxy whose relayed request or answer triggered the guardrail, if any.",
    )
    account = models.ForeignKey(
        "account.Account",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The account of the Proxy's caller, which was charged for the request.",
    )
    key_id = models.UUIDField(
        null=True,
        blank=True,
        help_text="The key_id of the Smarter API key that sent the Proxy's request, or null, e.g. for the web console.",
    )
    stage = models.CharField(max_length=16, choices=GuardrailStage)
    category = models.CharField(max_length=32, choices=GuardrailCategory)
    strategy = models.CharField(max_length=16, choices=GuardrailStrategy)
    action = models.CharField(max_length=16, choices=GuardrailAction)
    mode = models.CharField(max_length=16, choices=GuardrailMode)
    disposition = models.CharField(max_length=16, choices=GuardrailDisposition)
    severity = models.PositiveSmallIntegerField(default=DEFAULT_SEVERITY)
    confidence = models.FloatField(null=True, blank=True)
    excerpt = models.TextField(
        blank=True, null=True, help_text="What triggered the guardrail, masked for pii and secrets."
    )
    rationale = models.TextField(blank=True, null=True)
    error = models.TextField(blank=True, null=True, help_text="Why the guardrail failed to run, if it did.")
    reviewed = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Who marked the event as reviewed, or null, e.g. if it was reviewed before this was recorded.",
    )
    reviewed_at = models.DateTimeField(
        null=True, blank=True, help_text="When the event was marked as reviewed, or null."
    )

    def __str__(self) -> str:
        return f"{self.guardrail_name} {self.stage} {self.disposition}"


__all__ = [
    "AWAITING_REVIEW",
    "Guardrail",
    "GuardrailAction",
    "GuardrailCategory",
    "GuardrailDisposition",
    "GuardrailEvent",
    "GuardrailMode",
    "GuardrailStage",
    "GuardrailStrategy",
    "awaiting_review",
]
