"""Load the tool that opens a conversation's attached files.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .toolkit import AttachmentToolkit, attached_tokens


def load_toolkit(host: ToolkitHost) -> Optional[AttachmentToolkit]:
    """
    Load the tool, for a conversation in which the person attached a file.

    :param host: The prompt's harness.
    :returns: The toolkit, or None for a conversation without files, or a model that can't call tools.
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
