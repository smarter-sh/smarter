"""
Offer the LLM the action tools, with which it does something outside the chat, e.g. send an email.

An LLMClient's ``spec.config.actions`` sets them up and says where each one goes. See
:mod:`smarter.apps.backoffice.llmtool.actions`.
"""

from smarter.apps.backoffice.llmtool.actions.toolkit import ActionToolkit, actions_taken
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .memories import (
    MemoryToolsMixin,
)


class ActionToolsMixin(MemoryToolsMixin):
    """Offer the LLM the action tools, which Smarter answers itself, and whose sending the worker does."""

    def handle_actions(self) -> None:
        """
        Offer the LLM the action tools of the prompt's LLMClient, if its manifest sets any up.

        The tools are left out for a model that can't call tools. The conversation's earlier actions count toward
        ``spec.config.actions.maxPerConversation``, from their results in the thread.
        """
        self.action_toolkit = None
        prompt = self.prompt
        if prompt is None or prompt.llmclient is None:
            return
        settings = prompt.llmclient.actions_settings()
        if settings is None:
            return
        if str(self.model) in TOOLS_UNSUPPORTED_MODELS:
            return
        taken = 0
        if isinstance(self.messages, list):
            taken = actions_taken(self.messages)
        toolkit = ActionToolkit(
            llmclient_id=prompt.llmclient.pk,
            prompt_id=prompt.pk,
            settings=settings,
            taken=taken,
            screen_text=self.handle_action_guardrails,
        )
        if not toolkit.offered():
            return
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = toolkit.call
            llm_tool_presented.send(sender=self.handle_actions, tool=tool, plugin=None)
        self.action_toolkit = toolkit


__all__ = ["ActionToolsMixin"]
