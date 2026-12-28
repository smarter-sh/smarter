"""
The ``detector`` strategy, which matches built-in detectors of personal data and secrets.

The Guardrail's ``detectors`` names them, e.g. ``credit_card``. The detectors themselves are in
:mod:`smarter.apps.backoffice.guardrail.services.strategies.detectors`.
"""

from smarter.apps.backoffice.guardrail.manifest.enum import SAMGuardrailDetector
from smarter.apps.backoffice.guardrail.services.exceptions import GuardrailConfigError
from smarter.apps.backoffice.guardrail.services.normalization import (
    merge_matches,
    nested_encoding_matches,
)

from .base import BaseGuardrailStrategy, StrategyContext, StrategyMatch
from .detectors import DETECTORS, VIEW_DETECTORS, detect


class DetectorStrategy(BaseGuardrailStrategy):
    """Match a text segment with built-in, validated detectors.

    See :mod:`~smarter.apps.backoffice.guardrail.services.strategies.detectors`. ``nested_encoding`` reads the segment's
    decoded views instead of matching a pattern, so it works whether or not the Guardrail normalizes.
    """

    def evaluate(self, *, segment, guardrail, context: StrategyContext) -> StrategyMatch:
        """
        Find everything that the Guardrail's detectors detect in the segment.

        :param segment: The text segment.
        :param guardrail: The Guardrail, which supplies the strategy's configuration.
        :param context: Ambient evaluation context, which computes the segment's views once.
        :returns: A triggered match, with what was detected, or an untriggered one.
        :raises GuardrailConfigError: when the Guardrail has no detectors, or names an unknown one.
        """
        detectors = list(guardrail.settings.get("detectors") or [])
        if not detectors:
            raise GuardrailConfigError(f"Guardrail '{guardrail.name}' uses strategy detector but has no detectors.")
        pattern_detectors = []
        unknown = []
        for name in detectors:
            if name in DETECTORS:
                pattern_detectors.append(name)
            elif name not in VIEW_DETECTORS:
                unknown.append(name)
        if unknown:
            raise GuardrailConfigError(f"Guardrail '{guardrail.name}' has unknown detectors: {unknown}")
        matches = detect(segment.text, pattern_detectors)
        if SAMGuardrailDetector.NESTED_ENCODING.value in detectors:
            segment_views = context.views(segment.text)
            nested = nested_encoding_matches(segment.text, segment_views)
            matches = merge_matches(matches + nested, segment.text)
        if not matches:
            return StrategyMatch(triggered=False)
        found = sorted({match.label for match in matches if match.label})
        return StrategyMatch(
            triggered=True, confidence=1.0, matches=matches, rationale=f"Detected: {', '.join(found)}."
        )


__all__ = ["DetectorStrategy"]
