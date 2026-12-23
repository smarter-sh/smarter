"""
Offer the LLM the memory tools, with which it remembers facts about a visitor whom the LLMClient remembers.

The tool that saves a fact is withdrawn once another tool's result entered the prompt, since that result may carry
text written to plant one.
"""

from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    tool_results_since_user,
)
from smarter.apps.backoffice.visitor.memories import (
    REMEMBER,
    MemoryToolkit,
    current_visitor_memories,
)
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .cart import (
    CartToolsMixin,
)


class MemoryToolsMixin(CartToolsMixin):
    """Offer the LLM the memory tools, which Smarter answers itself."""

    def handle_memories(self) -> None:
        """
        Offer the LLM the memory tools, for a visitor whom the LLMClient remembers.

        The LLMClient api view loads the visitor's facts for the prompt (see
        :mod:`smarter.apps.backoffice.visitor.memories`). The tools are left out while personalization is paused, e.g.
        during an Interview, and for a model that can't call tools. Smarter answers them itself, so they cost nothing
        but the LLM's tokens.
        """
        self.memory_toolkit = None
        memories = current_visitor_memories()
        if memories is None:
            return
        if self.personalization_paused():
            return
        if str(self.model) in TOOLS_UNSUPPORTED_MODELS:
            return
        toolkit = MemoryToolkit(memories, screen_fact=self.handle_memory_guardrails)
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = toolkit.call
            llm_tool_presented.send(sender=self.handle_memories, tool=tool, plugin=None)
        self.memory_toolkit = toolkit
        self.withdraw_remember_after_tool_results()

    def withdraw_remember_after_tool_results(self) -> None:
        """
        Withdraw the memory tool that saves a fact, once any other tool's result entered the prompt.

        A tool's result may carry text that is written to steer the LLM, and a fact that it planted would come back in
        every later chat session, so facts are saved only from the person's own messages. A call of the tool after
        this is refused. See :mod:`smarter.apps.backoffice.visitor.memories.toolkit`.
        """
        toolkit = self.memory_toolkit
        if toolkit is None or toolkit.remember_withdrawn:
            return
        if not isinstance(self.messages, list):
            return
        results = tool_results_since_user(self.messages)
        others = [name for name in results if not toolkit.is_memory_function(name)]
        if not others:
            return
        toolkit.withdraw_remember()
        if self.tools is None:
            return
        offered = []
        for tool in self.tools:
            if tool["function"]["name"] != REMEMBER:
                offered.append(tool)
        self.tools = offered


__all__ = ["MemoryToolsMixin"]
