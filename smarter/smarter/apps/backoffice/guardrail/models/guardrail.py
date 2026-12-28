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
    """
    When a guardrail runs, i.e. which text it screens.

    :meth:`Guardrail.runs_on` says which stages ``both`` and ``all`` cover.
    """

    INPUT = "input", "Input (the user's message)"
    """The user's message, before it is sent to the LLM."""

    OUTPUT = "output", "Output (the LLM's reply)"
    """The LLM's reply, before it is returned to the user."""

    TOOL = "tool", "Tool (what a tool returns)"
    """What a tool returns, before the LLM reads it."""

    BOTH = "both", "Input & Output"
    """The user's message and the LLM's reply."""

    ALL = "all", "Input, Output & Tool"
    """The user's message, the LLM's reply, and what a tool returns.

    It includes neither definitions nor arguments.
    """

    DEFINITION = "definition", "Definition (an MCP server's tools and instructions)"
    """What an MCP server says about its tools, and its instructions, before the LLM is offered them."""

    ARGUMENTS = "arguments", "Arguments (a tool call's arguments)"
    """The arguments that the LLM chose for a tool call, before the call runs."""


class GuardrailCategory(models.TextChoices):
    """
    The risk that a guardrail addresses.

    Reports group events by it. It also decides how an event's excerpt is masked: see
    :func:`smarter.apps.backoffice.guardrail.services.events.mask`.
    """

    PII = "pii", "PII / Personal Data"
    """Personal data, e.g. a credit card number.

    A guardrail's event masks what it matched.
    """

    SECRETS = "secrets", "Secrets / Credentials"
    """Passwords, API keys and other credentials.

    A guardrail's event records only the length of what it matched.
    """

    PROMPT_INJECTION = "prompt_injection", "Prompt Injection"
    """Text that tries to give the LLM instructions of its own."""

    JAILBREAK = "jailbreak", "Jailbreak"
    """Text that tries to make the LLM ignore its rules."""

    TOXICITY = "toxicity", "Toxicity / Harassment"
    """Insults, harassment and hate."""

    SELF_HARM = "self_harm", "Self-harm"
    """Text about hurting oneself."""

    HALLUCINATION = "hallucination", "Hallucination / Factuality"
    """A reply that states something untrue."""

    OFF_TOPIC = "off_topic", "Off-topic / Scope"
    """Text outside of the application's subject."""

    COMPLIANCE = "compliance", "Regulatory / Compliance"
    """Text that breaks a law, or a policy of the organization."""

    FORMATTING = "formatting", "Formatting"
    """Text that doesn't have the required form."""

    CUSTOM = "custom", "Custom"
    """Any other risk.

    It is the default.
    """


class GuardrailStrategy(models.TextChoices):
    """
    How a guardrail detects what it guards against.

    The first three match characters, without a call to an LLM provider. The others call one, whose tokens are charged.
    """

    REGEX = "regex", "Regular Expression"
    """Match a regular expression."""

    KEYWORD = "keyword", "Keyword List"
    """Match a list of words or phrases."""

    DETECTOR = "detector", "Built-in Detectors"
    """Match the built-in detectors of personal data and secrets."""

    SEMANTIC = "semantic", "Semantic Similarity"
    """Compare the text's embedding with those of reference texts."""

    MODERATION = "moderation", "Moderation Model"
    """Ask a moderation model of an LLM provider."""

    LLM_JUDGE = "llm_judge", "LLM-as-Judge"
    """Ask an LLM to judge the text, with a prompt."""


class GuardrailAction(models.TextChoices):
    """
    What a guardrail does when it triggers.

    In monitor mode it does none of these: see :class:`GuardrailMode`.
    """

    LOG = "log", "Log"
    """Record the event, and continue."""

    FLAG = "flag", "Flag for Review"
    """Record the event for review, and continue."""

    REDACT = "redact", "Redact & Continue"
    """Replace every match with the replacement text, and continue."""

    TRANSFORM = "transform", "Transform & Continue"
    """Replace every match, as ``redact`` does, but a regular expression's replacement may refer to its groups."""

    BLOCK = "block", "Block"
    """Stop, and return the guardrail's message."""

    ESCALATE = "escalate", "Escalate to Human Review"
    """Record the event for human review, send the ``guardrail_escalated`` signal, and continue."""


class GuardrailMode(models.TextChoices):
    """
    Whether a guardrail acts, or only records what it would do.

    Monitor mode evaluates a new guardrail against real prompts, before it is enforced.
    """

    ENFORCE = "enforce", "Enforce"
    """Take the action."""

    MONITOR = "monitor", "Monitor"
    """Record that the guardrail triggered, and take no action."""


class GuardrailDisposition(models.TextChoices):
    """
    What a guardrail did, as recorded in a :class:`GuardrailEvent`.

    It can differ from the guardrail's action, e.g. in monitor mode, or when a match could not be redacted and was
    flagged instead.
    """

    LOGGED = "logged", "Logged"
    """It recorded the event only."""

    FLAGGED = "flagged", "Flagged"
    """It recorded the event for review."""

    REDACTED = "redacted", "Redacted"
    """It replaced what it matched."""

    TRANSFORMED = "transformed", "Transformed"
    """It rewrote what it matched."""

    BLOCKED = "blocked", "Blocked"
    """It stopped the prompt, because it triggered, or because it failed to run and is ``failClosed``."""

    ESCALATED = "escalated", "Escalated"
    """It recorded the event for human review."""

    MONITORED = "monitored", "Monitored (would have acted)"
    """It triggered in monitor mode, and took no action."""

    ERROR = "error", "Error"
    """It failed to run, and the prompt continued."""


AWAITING_REVIEW = (GuardrailDisposition.FLAGGED, GuardrailDisposition.ESCALATED)
"""The dispositions of events that await review, and are kept until they are reviewed."""


def awaiting_review() -> models.Q:
    """
    Return the condition of the events that await review.

    :returns: The condition, for ``filter()`` or ``exclude()``: flagged or escalated, and not reviewed.
    """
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
        """
        Return the fields of the guardrail's strategy, from ``config``.

        :returns: The fields, by their manifest names, e.g. ``keywords``. Empty if ``config`` is null.
        """
        return self.config if isinstance(self.config, dict) else {}

    @property
    def effective_replacement(self) -> str:
        """
        Return the text that replaces each match of redact.

        :returns: ``replacement``, or the default if it is null. An empty ``replacement`` deletes the matches.
        """
        return DEFAULT_REPLACEMENT if self.replacement is None else self.replacement

    @property
    def effective_message(self) -> str:
        """
        Return the message that the user gets when the guardrail blocks.

        :returns: ``message``, or the default if it is empty.
        """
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
        """Return the guardrail's name, the stage and the disposition."""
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
