"""The kind of an LLMClient manifest, on which its models and its broker depend."""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.LLM_CLIENT.value
"""The manifest's ``kind``: ``LLMClient``."""
