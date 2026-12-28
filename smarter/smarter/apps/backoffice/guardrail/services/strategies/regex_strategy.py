"""
``regex``: ``guardrail.pattern`` is a single Python regular expression.

``guardrail.config["flags"]`` may contain any of ``IGNORECASE``, ``MULTILINE`` and ``DOTALL``.
It defaults to ``["IGNORECASE"]``.
"""

import re
from functools import lru_cache

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.services.exceptions import GuardrailConfigError
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailMatch,
)

from .base import BaseGuardrailStrategy, StrategyContext, StrategyMatch
from .detectors import MAX_MATCHES

FLAGS = {"IGNORECASE": re.IGNORECASE, "MULTILINE": re.MULTILINE, "DOTALL": re.DOTALL}
"""The flags of Python's ``re`` module, by their names in a manifest."""


@lru_cache(maxsize=512)
def compile_pattern(pattern: str, flags: tuple[str, ...]) -> re.Pattern:
    """
    Compile a regular expression with named flags, once per process.

    :param pattern: The regular expression.
    :param flags: Names of :data:`FLAGS`.
    :returns: The compiled pattern.
    :raises GuardrailConfigError: If a flag is unknown, or the pattern does not compile.
    """
    combined = 0
    for flag in flags:
        try:
            combined |= FLAGS[flag]
        except KeyError as e:
            raise GuardrailConfigError(f"Unknown regex flag '{flag}'") from e
    try:
        return re.compile(pattern, combined)
    except re.error as e:
        raise GuardrailConfigError(f"Invalid regex pattern: {e}") from e


def compiled_pattern(guardrail: Guardrail) -> re.Pattern:
    """
    Return the Guardrail's compiled pattern.

    :param guardrail: The Guardrail, whose ``flags`` are ``IGNORECASE`` by default.
    :returns: The compiled pattern.
    :raises GuardrailConfigError: If the Guardrail has no pattern, or an invalid one.
    """
    if not guardrail.pattern:
        raise GuardrailConfigError(f"Guardrail '{guardrail.name}' uses strategy regex but has no pattern.")
    flags = guardrail.settings.get("flags")
    return compile_pattern(guardrail.pattern, tuple(["IGNORECASE"] if flags is None else flags))


class RegexStrategy(BaseGuardrailStrategy):
    """Match a text segment against a regular expression."""

    def evaluate(self, *, segment, guardrail, context: StrategyContext) -> StrategyMatch:
        """
        Find every match of ``guardrail.pattern`` in the segment, ignoring empty matches.

        :param segment: The text segment.
        :param guardrail: The Guardrail, which supplies the strategy's configuration.
        :param context: Ambient evaluation context. Unused.
        :returns: A triggered match, with at most ``MAX_MATCHES`` matches, or an untriggered one.
        """
        pattern = compiled_pattern(guardrail)
        all_matches = []
        for m in pattern.finditer(segment.text):
            if m.end() > m.start():
                all_matches.append(GuardrailMatch(start=m.start(), end=m.end(), text=m.group(0)))
        matches = all_matches[:MAX_MATCHES]
        if not matches:
            return StrategyMatch(triggered=False)
        return StrategyMatch(
            triggered=True,
            confidence=1.0,
            matches=matches,
            rationale=f"Matched the regular expression {len(matches)} time(s).",
        )


__all__ = ["RegexStrategy", "compile_pattern", "compiled_pattern"]
