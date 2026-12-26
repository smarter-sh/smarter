"""
Load the toolkit with which the LLM reopens a conversation's attachments.

The loader is registered in :mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .toolkit import AttachmentToolkit, attached_tokens


def load_toolkit(host: ToolkitHost) -> Optional[AttachmentToolkit]:
    """
    Load the attachment toolkit, if the conversation contains any attachments.

    :param host: The prompt's harness.
    :returns: The toolkit, or None if the conversation has no attachments or the model does not support tool calls.
    """
    prompt = host.prompt
    if prompt is None or not isinstance(host.messages, list):
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        return None
    tokens = attached_tokens(host.messages)
    if not tokens:
        return None
    return AttachmentToolkit(prompt_id=prompt.pk, tokens=tokens)


__all__ = ["load_toolkit"]
