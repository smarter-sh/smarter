"""
Provides the defaults and the limits of the Guardrail manifest's fields.

The manifest's model enforces the limits when a manifest is applied. The strategies use the same defaults when a prompt
runs, for a field that the manifest leaves out.
"""

from smarter_types import SAMKinds

from smarter.apps.backoffice.provider.const import (  # noqa: F401  # pylint: disable=unused-import
    DEFAULT_EMBEDDING_MODEL,
)

MANIFEST_KIND = SAMKinds.GUARDRAIL.value
"""The ``kind`` of the manifest: Guardrail."""

DEFAULT_PRIORITY = 100
"""Default evaluation order of a Guardrail.

Lower runs first.
"""
DEFAULT_SEVERITY = 3
"""Default severity of a Guardrail, from 1 (low) to 5 (critical)."""
DEFAULT_REPLACEMENT = "[REDACTED]"
"""Default text that replaces the matches of a redact action."""
DEFAULT_MESSAGE = "This request was blocked by a guardrail."
"""Default user-facing message of a block action."""
DEFAULT_PROVIDER = "openai"
"""Default LLM provider of the semantic, moderation and llm_judge strategies."""
DEFAULT_JUDGE_MODEL = "gpt-6-luna"
"""Default model of the llm_judge strategy."""
DEFAULT_MODERATION_MODEL = "omni-moderation-latest"
"""Default model of the moderation strategy."""
DEFAULT_THRESHOLD = 0.8
"""Default confidence threshold of the scored strategies."""

MAX_PATTERN_LENGTH = 4000
"""The most characters of a ``pattern``."""

MAX_KEYWORDS = 500
"""The most ``keywords`` that a guardrail can have."""

MAX_REFERENCE_TEXTS = 50
"""The most ``referenceTexts`` that a guardrail can have."""

MAX_JUDGE_PROMPT_LENGTH = 8000
"""The most characters of a ``judgePrompt``."""

MAX_MESSAGE_LENGTH = 1000
"""The most characters of the ``message`` of a block action."""
