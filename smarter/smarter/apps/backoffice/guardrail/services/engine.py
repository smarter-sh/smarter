"""
Evaluate one guardrail against a payload.

:class:`GuardrailEngine` runs a guardrail's strategy on each text segment of a payload, and
returns a :class:`~smarter.apps.backoffice.provider.services.text_completion.contracts.GuardrailOutcome`
with a finding for each segment that triggered. It knows nothing of actions or events:
:class:`~smarter.apps.backoffice.guardrail.services.pipeline.GuardrailPipeline` runs the engine and the
actions, one guardrail at a time, so that each guardrail sees the payload as changed by the
guardrails before it.

The ``regex``, ``keyword`` and ``detector`` strategies match characters, so text can be written to
slip past them, e.g. with zero-width spaces, look-alike letters or base64. Unless a guardrail's
``normalize`` is false, the engine also runs these strategies on the other readings of each
segment that :mod:`~smarter.apps.backoffice.guardrail.services.normalization` returns, and reports what they
find where it is in the original text.
"""

import time
import traceback

from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailStrategy
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailFinding,
    GuardrailOutcome,
    GuardrailPayload,
    GuardrailStage,
    TextSegment,
)
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .exceptions import GuardrailServiceError
from .normalization import merge_matches, original_matches
from .strategies.base import BaseGuardrailStrategy, StrategyContext, StrategyMatch
from .strategies.detectors import MAX_MATCHES
from .strategies.registry import get_strategy
from .text_extraction import extract_segments

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])

NORMALIZING_STRATEGIES = (GuardrailStrategy.REGEX, GuardrailStrategy.KEYWORD, GuardrailStrategy.DETECTOR)
"""The strategies that match characters, and so also run on a segment's normalized and decoded readings."""


def normalizes(guardrail: Guardrail) -> bool:
    """
    Return whether a guardrail also matches the normalized and decoded readings of a text.

    :param guardrail: The guardrail.
    :returns: True for a strategy of :data:`NORMALIZING_STRATEGIES`, unless the guardrail's ``normalize`` is false.
    """
    if guardrail.strategy not in NORMALIZING_STRATEGIES:
        return False
    setting = guardrail.settings.get("normalize", True)
    return setting is not False


def evaluate_segment(
    strategy: BaseGuardrailStrategy, segment: TextSegment, guardrail: Guardrail, context: StrategyContext
) -> StrategyMatch:
    """
    Run a strategy on a segment, and, if the guardrail normalizes, on each of the segment's other readings.

    Matches found in a reading are reported where they are in the segment's text, merged with the matches in the text
    itself, so that a redaction replaces each part of the text once.

    :param strategy: The guardrail's strategy.
    :param segment: The segment.
    :param guardrail: The guardrail.
    :param context: Ambient evaluation context.
    :returns: The strategy's match on the segment, with the matches in its readings added.
    """
    match = strategy.evaluate(segment=segment, guardrail=guardrail, context=context)
    if not normalizes(guardrail):
        return match
    found_in: list[str] = []
    matches = list(match.matches)
    for view in context.views(segment.text):
        view_segment = TextSegment(path=segment.path, text=view.text)
        view_match = strategy.evaluate(segment=view_segment, guardrail=guardrail, context=context)
        if not view_match.triggered:
            continue
        found_in.append(view.kind)
        matches.extend(original_matches(view, view_match.matches, segment.text))
    if not found_in:
        return match
    merged = merge_matches(matches, segment.text)[:MAX_MATCHES]
    kinds = ", ".join(sorted(set(found_in)))
    rationale = f"Matched {len(merged)} time(s), including in the {kinds} text."
    if match.triggered and match.rationale:
        rationale = f"{match.rationale} Also matched in the {kinds} text."
    retval = StrategyMatch(triggered=True, confidence=1.0, matches=merged, rationale=rationale)
    return retval


class GuardrailEngine:
    """Evaluate guardrails against payloads.

    Stateless.
    """

    def evaluate(
        self,
        guardrail: Guardrail,
        payload: GuardrailPayload,
        stage: GuardrailStage,
        context: StrategyContext,
    ) -> GuardrailOutcome:
        """
        Evaluate one guardrail against every text segment of the payload.

        Any exception raised by the strategy is recorded in the outcome's ``error``, rather than raised, so that one
        failing guardrail cannot take down the prompt. Of an unexpected exception, only the type and the stack are
        recorded and logged, because its message may quote the text that was screened.

        :param guardrail: The guardrail.
        :param payload: What the stage screens, as JSON, e.g. a request's messages or a chat completion.
        :param stage: The stage, which says where the payload's text is.
        :param context: Ambient evaluation context.
        :returns: The outcome, with a finding for each segment that triggered.
        """
        start = time.monotonic()
        findings: list[GuardrailFinding] = []
        error: str | None = None
        try:
            strategy = get_strategy(guardrail.strategy)
            for segment in extract_segments(payload, stage):
                match = evaluate_segment(strategy, segment, guardrail, context)
                if not match.triggered:
                    continue
                findings.append(
                    GuardrailFinding(
                        guardrail_id=guardrail.pk,
                        guardrail_name=guardrail.name,
                        category=guardrail.category,
                        strategy=guardrail.strategy,
                        action=guardrail.action,
                        severity=guardrail.severity,
                        triggered=True,
                        confidence=match.confidence,
                        matches=match.matches,
                        segment_path=segment.path,
                        rationale=match.rationale,
                    )
                )
        except GuardrailServiceError as e:
            error = str(e)
            logger.error("Guardrail '%s' failed to evaluate: %s", guardrail.name, error)
        except Exception as e:  # pylint: disable=broad-exception-caught
            error = f"Unexpected error: {type(e).__name__}"
            # the lines of the stack, without the exception's message, which a traceback would end with.
            stack = "".join(traceback.format_tb(e.__traceback__))
            logger.error("Guardrail '%s' failed to evaluate: %s\n%s", guardrail.name, error, stack)
        return GuardrailOutcome(
            guardrail_id=guardrail.pk,
            guardrail_name=guardrail.name,
            mode=guardrail.mode,
            fail_closed=guardrail.fail_closed,
            priority=guardrail.priority,
            findings=findings,
            error=error,
            duration_ms=(time.monotonic() - start) * 1000,
        )


__all__ = ["GuardrailEngine", "evaluate_segment", "normalizes"]
