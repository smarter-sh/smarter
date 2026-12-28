"""
Base class for guardrail strategies.

Each :class:`~smarter.apps.backoffice.guardrail.models.GuardrailStrategy` has exactly one concrete
subclass, registered in :mod:`smarter.apps.backoffice.guardrail.services.strategies.registry`. A
strategy's job is narrow: given a text segment and the Guardrail that owns it, decide whether
it triggers, with what confidence, and, for the strategies that can, where. What happens next
(block, redact, flag and so on) is the job of :mod:`smarter.apps.backoffice.guardrail.services.actions`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel, Field, PrivateAttr

from smarter.apps.backoffice.guardrail.manifest.models.guardrail.const import (
    DEFAULT_THRESHOLD,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.services.normalization import View, views
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailMatch,
    GuardrailStage,
    TextSegment,
)


class StrategyContext(BaseModel):
    """
    Ambient information a strategy may need beyond the text itself.

    One context lasts for one evaluation of a payload by a stage's guardrails, and keeps the
    normalized and decoded readings of the texts they screen (:meth:`views`).

    :ivar stage: Which side of the model call is being evaluated.
    :ivar request_uid: A caller-supplied identifier for correlating strategy calls with a request.
    """

    model_config = {"arbitrary_types_allowed": True}

    stage: GuardrailStage
    request_uid: str | None = None

    _views: dict[str, list[View]] = PrivateAttr(default_factory=dict)

    def views(self, text: str) -> list[View]:
        """
        Return a text's other readings, computed once per text for the context's whole evaluation.

        Every normalizing guardrail of a stage screens the same texts, so the first one computes their readings and the
        rest reuse them. A redaction changes a text, and its new text gets readings of its own. Callers must not change
        the list or its views.

        :param text: The text.
        :returns: The text's readings, as :func:`~smarter.apps.backoffice.guardrail.services.normalization.views`
            returns them.
        """
        cached = self._views.get(text)
        if cached is not None:
            return cached
        computed = views(text)
        self._views[text] = computed
        return computed


class StrategyMatch(BaseModel):
    """
    What a strategy hands back for a single segment.

    :ivar triggered: Whether the segment matched the guardrail.
    :ivar confidence: A confidence score in ``[0.0, 1.0]``. The deterministic strategies report
        ``1.0`` when they trigger.
    :ivar matches: Where the segment matched, for the strategies that locate what they match.
    :ivar rationale: A human-readable explanation, for events and logs.
    """

    triggered: bool
    confidence: float | None = None
    matches: list[GuardrailMatch] = Field(default_factory=list)
    rationale: str | None = None


class BaseGuardrailStrategy(ABC):
    """
    Abstract base for all guardrail strategies.

    Instances are stateless and safe to reuse across requests.
    """

    @abstractmethod
    def evaluate(self, *, segment: TextSegment, guardrail: Guardrail, context: StrategyContext) -> StrategyMatch:
        """
        Evaluate a single text segment against a single Guardrail.

        :param segment: The text segment.
        :param guardrail: The Guardrail, which supplies the strategy's configuration.
        :param context: Ambient evaluation context.
        :returns: Whether the segment triggered the guardrail, and how.
        :raises GuardrailConfigError: If the Guardrail's configuration is invalid for the
            strategy. A misconfigured guardrail must fail loudly, rather than silently pass.
        :raises GuardrailProviderError: If a call to an LLM provider fails.
        """
        raise NotImplementedError

    @staticmethod
    def threshold(guardrail: Guardrail) -> float:
        """
        Return the confidence at which a Guardrail triggers.

        :param guardrail: The Guardrail.
        :returns: Its ``threshold``, or the default if it has none.
        """
        return DEFAULT_THRESHOLD if guardrail.threshold is None else guardrail.threshold


__all__ = ["BaseGuardrailStrategy", "StrategyContext", "StrategyMatch"]
