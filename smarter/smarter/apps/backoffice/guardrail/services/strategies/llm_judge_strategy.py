"""
The ``llm_judge`` strategy, which asks an LLM to judge a text, with the Guardrail's ``judgePrompt``.

The prompt's ``{text}`` placeholder is replaced with the text. The LLM must reply with a JSON object:
``{"triggered": true or false, "confidence": 0.0 to 1.0, "rationale": "..."}``. The guardrail triggers when the judge
says so, with a confidence that reaches the Guardrail's ``threshold``.

The judge runs at temperature 0, so that its verdicts are as deterministic as possible, unless the Guardrail's
``config`` has a ``temperature``, which a manifest can't set.
"""

from smarter.apps.backoffice.guardrail.manifest.models.guardrail.const import (
    DEFAULT_JUDGE_MODEL,
)
from smarter.apps.backoffice.guardrail.services.exceptions import GuardrailConfigError

from .base import BaseGuardrailStrategy, StrategyContext, StrategyMatch
from .clients import get_client


class LLMJudgeStrategy(BaseGuardrailStrategy):
    """Match a text segment by asking an LLM to judge it."""

    def evaluate(self, *, segment, guardrail, context: StrategyContext) -> StrategyMatch:
        """
        Render the judge prompt for the segment, and run it.

        Calls the Guardrail's LLM provider.

        :param segment: The text segment.
        :param guardrail: The Guardrail, which supplies the strategy's configuration.
        :param context: Ambient evaluation context. Unused.
        :returns: A match that is triggered when the judge says so with at least the Guardrail's
            threshold of confidence.
        :raises GuardrailConfigError: when ``judgePrompt`` has no ``{text}`` placeholder, or is not a
            valid template.
        :raises GuardrailProviderError: when the judge call fails.
        """
        template = guardrail.settings.get("judgePrompt") or ""
        if "{text}" not in template:
            raise GuardrailConfigError(
                f"Guardrail '{guardrail.name}' uses strategy llm_judge but its judgePrompt has no {{text}} placeholder."
            )
        try:
            prompt = template.format(text=segment.text)
        except (KeyError, IndexError, ValueError) as e:
            raise GuardrailConfigError(
                f"Guardrail '{guardrail.name}': its judgePrompt is not a valid template: {e}"
            ) from e
        model = guardrail.settings.get("model") or DEFAULT_JUDGE_MODEL
        temperature = float(guardrail.settings.get("temperature", 0.0))
        verdict = get_client(guardrail).judge(prompt, model=model, temperature=temperature)
        threshold = self.threshold(guardrail)
        return StrategyMatch(
            triggered=verdict.triggered and verdict.confidence >= threshold,
            confidence=verdict.confidence,
            rationale=verdict.rationale or "The LLM judge gave no rationale.",
        )


__all__ = ["LLMJudgeStrategy"]
