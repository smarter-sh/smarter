"""
The guardrail service, which runs guardrails on the text of a prompt.

:class:`~smarter.apps.backoffice.guardrail.services.pipeline.GuardrailPipeline` is its entry point: it runs the
guardrails of an LLMClient or a Proxy on what the user, the LLM and its tools send each other. The other modules are its
implementation:

- ``engine`` runs one guardrail, with its strategy, from ``strategies``;
- ``actions`` redacts, blocks and so on, and ``events`` records it;
- ``text_extraction`` finds the text to screen in a message, and ``normalization`` sees through text that is disguised;
- ``charges`` charges the tokens that a guardrail used, and ``visibility`` decides who sees its events.
"""

from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailFinding,
    GuardrailMatch,
    GuardrailOutcome,
    GuardrailStage,
    PipelineDisposition,
    PipelineResult,
)

from .exceptions import (
    GuardrailBlockedError,
    GuardrailConfigError,
    GuardrailProviderError,
    GuardrailServiceError,
    GuardrailStrategyNotImplementedError,
)
from .pipeline import GuardrailPipeline

__all__ = [
    "GuardrailPipeline",
    "PipelineResult",
    "PipelineDisposition",
    "GuardrailStage",
    "GuardrailOutcome",
    "GuardrailFinding",
    "GuardrailMatch",
    "GuardrailServiceError",
    "GuardrailConfigError",
    "GuardrailProviderError",
    "GuardrailStrategyNotImplementedError",
    "GuardrailBlockedError",
]
