"""
Load the memory tools, with which the LLM remembers facts about a visitor whom the LLMClient remembers.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .context import current_visitor_memories
from .toolkit import MemoryToolkit


def load_toolkit(host: ToolkitHost) -> Optional[MemoryToolkit]:
    """
    Load the memory tools, for a visitor whom the LLMClient remembers.

    The LLMClient api view loads the visitor's facts for the prompt (see
    :mod:`smarter.apps.backoffice.visitor.memories`). The tools are left out while personalization is paused, e.g.
    during an Interview, and for a model that can't call tools. Smarter answers them itself, so they cost nothing but
    the LLM's tokens. The tool that saves a fact is withdrawn once another tool's result entered the prompt (see
    :meth:`MemoryToolkit.withdraw_after_tool_results`).

    :param host: The prompt's harness.
    :returns: The toolkit, or None if the prompt doesn't remember its visitor.
    """
    memories = current_visitor_memories()
    if memories is None:
        return None
    if host.personalization_paused():
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        return None
    toolkit = MemoryToolkit(memories, screen_fact=host.handle_memory_guardrails)
    return toolkit


__all__ = ["load_toolkit"]
