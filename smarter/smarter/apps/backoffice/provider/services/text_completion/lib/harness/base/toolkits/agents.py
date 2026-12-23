"""
Offer the LLM the agent tools, with which it asks another LLMClient a question.

An LLMClient's ``spec.config.agents`` lists the LLMClients that it may ask. See
:mod:`smarter.apps.backoffice.llmtool.agents`.
"""

from smarter.apps.backoffice.llmtool.agents.toolkit import AgentToolkit, questions_asked
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .actions import (
    ActionToolsMixin,
)


class AgentToolsMixin(ActionToolsMixin):
    """Offer the LLM the agent tools, which Smarter answers by prompting the other LLMClient in-process."""

    def handle_agents(self) -> None:
        """
        Offer the LLM a tool for each LLMClient that the prompt's LLMClient may ask, if its manifest lists any.

        The tools are left out for a model that can't call tools, and an agent that the prompt already passed through,
        or that would take the question deeper than the platform allows, is left out too. The conversation's earlier
        questions count toward ``spec.config.agents.maxPerConversation``, from their answers in the thread.
        """
        self.agent_toolkit = None
        prompt = self.prompt
        if prompt is None or prompt.llmclient is None:
            return
        llmclient = prompt.llmclient
        max_per_conversation = llmclient.agents_max_per_conversation
        if max_per_conversation is None:
            return
        if str(self.model) in TOOLS_UNSUPPORTED_MODELS:
            return
        # imported here: the LLMClient models import the plugins, which import the harness's packages.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientAgent

        links = LLMClientAgent.links_of(llmclient)
        if not links:
            return
        asked = 0
        if isinstance(self.messages, list):
            asked = questions_asked(self.messages)
        toolkit = AgentToolkit(
            llmclient=llmclient,
            prompt=prompt,
            links=links,
            max_per_conversation=max_per_conversation,
            asked=asked,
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
            llm_tool_presented.send(sender=self.handle_agents, tool=tool, plugin=None)
        self.agent_toolkit = toolkit


__all__ = ["AgentToolsMixin"]
