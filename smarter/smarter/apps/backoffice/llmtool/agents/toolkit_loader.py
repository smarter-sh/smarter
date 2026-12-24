"""Load the agent tools, with which the LLM asks the LLMClients that its ``spec.config.agents`` lists.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .toolkit import AgentToolkit, questions_asked


def load_toolkit(host: ToolkitHost) -> Optional[AgentToolkit]:
    """
    Load a tool for each LLMClient that the prompt's LLMClient may ask, if its manifest lists any.

    The tools are left out for a model that can't call tools, and an agent that the prompt already passed through, or
    that would take the question deeper than the platform allows, is left out too. The conversation's earlier questions
    count toward ``spec.config.agents.maxPerConversation``, from their answers in the thread. Smarter answers the tools
    by prompting the other LLMClient in-process.

    :param host: The prompt's harness.
    :returns: The toolkit, or None if the prompt offers no agent tools.
    """
    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    llmclient = prompt.llmclient
    max_per_conversation = llmclient.agents_max_per_conversation
    if max_per_conversation is None:
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        return None
    # imported here: the LLMClient models import the plugins, which import the harness's packages.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.models import LLMClientAgent

    links = LLMClientAgent.links_of(llmclient)
    if not links:
        return None
    asked = 0
    messages = host.messages
    if isinstance(messages, list):
        asked = questions_asked(messages)
    toolkit = AgentToolkit(
        llmclient=llmclient,
        prompt=prompt,
        links=links,
        max_per_conversation=max_per_conversation,
        asked=asked,
    )
    if not toolkit.offered():
        return None
    return toolkit


__all__ = ["load_toolkit"]
