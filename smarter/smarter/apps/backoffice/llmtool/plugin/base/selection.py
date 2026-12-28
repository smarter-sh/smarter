"""
Whether a plugin is selected for a prompt, and what it adds to the system prompt.

A plugin whose selector's directive is ``always`` is selected for every prompt. Any other is selected when the person's
messages refer to one of its search terms, which :mod:`smarter.apps.backoffice.llmtool.nlp` decides.
"""

from collections.abc import Sequence
from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.nlp import does_refer_to
from smarter.apps.backoffice.llmtool.signals import plugin_selected
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    with_content,
)
from smarter.apps.core.account.models import User
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django import waffle
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text

from .common import SmarterPluginError
from .readiness import PluginReadiness


class PluginSelection(PluginReadiness):
    """
    The part of a plugin that decides whether its tool is offered to the LLM.

    A selected plugin also adds its own system prompt to the conversation's, with :meth:`customize_prompt`, so that the
    LLM knows how to use the tool.
    """

    def selected(
        self, user: User, input_text: Optional[str] = None, messages: Optional[Sequence[SmarterThreadMessage]] = None
    ) -> bool:
        """
        Return whether the plugin is selected for a prompt, so that its tool is offered to the LLM.

        A plugin that is not ready never is. One whose directive is ``always`` always is. Otherwise, it is selected if
        one of its search terms is found, in this order:

        1. in ``input_text``;
        2. in one of the person's own ``messages``;
        3. in ``input_text`` as a synonym, if the waffle switch enable_plugin_thesaurus_matching is on.

        A match sends the signal ``plugin_selected``, and is remembered: the plugin stays selected.

        :param user: The user whose prompt it is.
        :param input_text: The person's new message, if any.
        :param messages: The conversation's messages, if any.
        :returns: True if the plugin is selected.
        """

        if not self.ready:
            return False
        if not self.plugin_selector:
            return False
        if self._selected:
            return True

        if self.plugin_selector.directive == SAMPluginCommonSpecSelectorKeyDirectiveValues.ALWAYS.value:
            self._selected = True
            return self._selected

        # the chat's text as it is written first, then its thesaurus-based matches.
        return (
            self._selected_by_text(input_text)
            or self._selected_by_messages(user, messages)
            or self._selected_by_thesaurus(input_text)
        )

    def _matching_search_term(self, text: str, use_thesaurus: bool = False) -> Optional[str]:
        """
        Return the first of the selector's search terms that the text refers to.

        :param text: The text to search.
        :param use_thesaurus: Whether a synonym of a search term counts.
        :returns: The search term, or None if the text refers to none of them.
        """
        search_terms = self.plugin_selector.search_terms if self.plugin_selector else None
        for search_term in search_terms or []:
            if does_refer_to(prompt=text, search_term=search_term, use_thesaurus=use_thesaurus):
                return search_term
        return None

    def _selected_by_text(self, input_text: Optional[str], use_thesaurus: bool = False) -> bool:
        """
        Select the plugin if the input text refers to one of its search terms.

        :param input_text: The text to search, if any.
        :param use_thesaurus: Whether a synonym of a search term counts.
        :returns: Whether the plugin was selected.
        """
        if not input_text:
            return False
        search_term = self._matching_search_term(input_text, use_thesaurus=use_thesaurus)
        if search_term is None:
            return False
        self._selected = True
        plugin_selected.send(
            sender=self.selected,
            plugin=self,
            user=self.user_profile.cached_user if self.user_profile else None,
            input_text=input_text,
            search_term=search_term,
        )
        return True

    def _selected_by_thesaurus(self, input_text: Optional[str]) -> bool:
        """
        Select the plugin if the input text has a synonym of one of its search terms.

        It runs only if the enable_plugin_thesaurus_matching waffle switch is on.

        :param input_text: The text to search, if any.
        :returns: Whether the plugin was selected.
        """
        if not input_text:
            return False
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_PLUGIN_THESAURUS_MATCHING):
            return False
        return self._selected_by_text(input_text, use_thesaurus=True)

    def _selected_by_messages(self, user: User, messages: Optional[Sequence[SmarterThreadMessage]]) -> bool:
        """
        Select the plugin if one of the user's messages refers to one of its search terms.

        :param user: The user whose chat it is.
        :param messages: The chat's messages, if any.
        :returns: Whether the plugin was selected.
        """
        for message in messages or []:
            # a client may send a role in any case, e.g. USER.
            role = str(role_of(message)).lower()
            if role != OpenAIMessageKeys.USER_MESSAGE_KEY:
                continue
            content = content_text(content_of(message))
            search_term = self._matching_search_term(content)
            if search_term is None:
                continue
            self._selected = True
            plugin_selected.send(
                sender=self.selected,
                plugin=self,
                user=user,
                messages=messages,
                search_term=search_term,
            )
            return True
        return False

    def customize_prompt(self, messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
        """
        Modify the system prompt based on the plugin object.

        :param messages: The list of messages to customize.
        :returns: The customized list of messages.
        """

        if not self.ready:
            raise SmarterPluginError("Plugin is not ready.")
        if not messages:
            raise SmarterValueError("Messages is empty.")
        if not self.plugin_prompt or not self.plugin_prompt.system_role:
            raise SmarterPluginError("Plugin prompt or system role is not set.")

        messages_copy = list(messages)
        for i, message in enumerate(messages_copy):
            if role_of(message) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
                system_role = content_text(content_of(message))
                if self.plugin_prompt.system_role in system_role:
                    # the persisted thread keeps the system message that an earlier prompt customized.
                    break
                custom_prompt = system_role + "\n\nAnd also:\n" + self.plugin_prompt.system_role
                messages_copy[i] = with_content(message, custom_prompt)
                break

        return messages_copy
