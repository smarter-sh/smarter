"""
Offer the LLM the media tools, with which it draws an image, changes one, or reads a text aloud.

An LLMClient's ``spec.config.media`` sets them up, and chooses each one's Provider, model and settings. See
:mod:`smarter.apps.backoffice.llmtool.media`.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.media.toolkit import MediaToolkit
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .actions import (
    ActionToolsMixin,
)


class MediaToolsMixin(ActionToolsMixin):
    """Offer the LLM the media tools, which Smarter answers itself, with the Providers that the manifest names."""

    def handle_media(self) -> None:
        """
        Offer the LLM the media tools of the prompt's LLMClient, if its manifest sets any up.

        The tools are left out for a model that can't call tools. The conversation's earlier files count toward
        ``spec.config.media.maxPerConversation``, from their results in the thread. Each file is charged to the
        LLMClient, and to whoever pays for the prompt's completion: the person billed, their account, and the Smarter
        API key.
        """
        self.media_toolkit = None
        prompt = self.prompt
        if prompt is None or prompt.llmclient is None:
            return
        llmclient = prompt.llmclient
        settings = llmclient.media_settings()
        if settings is None:
            return
        if str(self.model) in TOOLS_UNSUPPORTED_MODELS:
            return
        charged, user_id = self.media_charges(llmclient.record_locator)
        messages = []
        if isinstance(self.messages, list):
            messages = self.messages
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
            llm_tool_presented.send(sender=self.handle_media, tool=tool, plugin=None)
        self.media_toolkit = toolkit

    def media_charges(self, llmclient_locator: str) -> tuple[list[str], Optional[int]]:
        """
        Return who pays for the prompt's files: the LLMClient, and whoever pays for its completion.

        :param llmclient_locator: The LLMClient's record locator.
        :returns: The record locators to charge (the LLMClient, the person billed, their account, and the Smarter API
            key, if any), and the id of the user billed, for the journal.
        """
        charged = [llmclient_locator]
        user_id = None
        billed_user_profile = self.billed_user_profile
        if billed_user_profile is not None:
            charged.append(billed_user_profile.record_locator)
            charged.append(billed_user_profile.account.record_locator)
            user_id = billed_user_profile.user.pk
        if self.smarter_api_key is not None:
            charged.append(self.smarter_api_key.record_locator)
        return charged, user_id


__all__ = ["MediaToolsMixin"]
