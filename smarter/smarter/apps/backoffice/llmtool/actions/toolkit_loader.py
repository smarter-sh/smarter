"""Load the action tools that an LLMClient's ``spec.config.actions`` sets up.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .toolkit import ActionToolkit, actions_taken


def load_toolkit(host: ToolkitHost) -> Optional[ActionToolkit]:
    """
    Load the action tools of the prompt's LLMClient, if its manifest sets any up.

    The tools are left out for a model that can't call tools. The conversation's earlier actions count toward
    ``spec.config.actions.maxPerConversation``, from their results in the thread. Smarter answers the tools itself,
    and the worker does the sending.

    :param host: The prompt's harness.
    :returns: The toolkit, or None if the prompt offers no action tools.
    """
    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    settings = prompt.llmclient.actions_settings()
    if settings is None:
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        return None
    taken = 0
    messages = host.messages
    if isinstance(messages, list):
        taken = actions_taken(messages)
    toolkit = ActionToolkit(
        llmclient_id=prompt.llmclient.pk,
        prompt_id=prompt.pk,
        settings=settings,
        taken=taken,
        screen_text=host.handle_action_guardrails,
    )
    if not toolkit.offered():
        return None
    return toolkit


__all__ = ["load_toolkit"]
