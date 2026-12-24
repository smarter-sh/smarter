"""Load the media tools that an LLMClient's ``spec.config.media`` sets up.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .toolkit import MediaToolkit


def load_toolkit(host: ToolkitHost) -> Optional[MediaToolkit]:
    """
    Load the media tools of the prompt's LLMClient, if its manifest sets any up.

    The tools are left out for a model that can't call tools. The conversation's earlier files count toward
    ``spec.config.media.maxPerConversation``, from their results in the thread. Each file is charged to the
    LLMClient, and to whoever pays for the prompt's completion: the person billed, their account, and the Smarter API
    key.

    :param host: The prompt's harness.
    :returns: The toolkit, or None if the prompt offers no media tools.
    """
    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    llmclient = prompt.llmclient
    settings = llmclient.media_settings()
    if settings is None:
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        return None
    charged, user_id = host.media_charges(llmclient.record_locator)
    messages = []
    if isinstance(host.messages, list):
        messages = host.messages
    owner = None
    if llmclient.user_profile is not None:
        owner = llmclient.user_profile.user
    toolkit = MediaToolkit(
        llmclient_locator=llmclient.record_locator,
        prompt_id=prompt.pk,
        settings=settings,
        default_provider=llmclient.provider,
        owner=owner,
        messages=messages,
        charged_locators=charged,
        user_id=user_id,
        screen_text=host.handle_action_guardrails,
    )
    if not toolkit.offered():
        return None
    return toolkit


__all__ = ["load_toolkit"]
