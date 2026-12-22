"""A plugin's part in a chat: when it is selected, and what it adds to the system prompt."""

from collections.abc import Sequence
from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.nlp import does_refer_to
from smarter.apps.backoffice.llmtool.plugin.base.common import SmarterPluginError
from smarter.apps.backoffice.llmtool.plugin.base.readiness import PluginReadiness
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
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text


class PluginSelection(PluginReadiness):
    """Matches a chat with a plugin's selector, and adds the plugin's system role to the chat's system prompt."""

    def selected(
        self, user: User, input_text: Optional[str] = None, messages: Optional[Sequence[SmarterThreadMessage]] = None
    ) -> bool:
        """
        Determine whether the plugin should be selected for a given user and input context.

        This method evaluates plugin selection logic based on the plugin's selector directive,
        search terms, and optionally provided input text or message history. It supports both
        direct text matching and message-based matching, using the plugin's configured search terms.

        Selection is performed as follows:

        - If the plugin selector directive is set to ``ALWAYS``, the plugin is automatically selected.
        - If ``input_text`` is provided, the method checks if any search term matches the input using
          the NLP utility ``does_refer_to``. If a match is found, the plugin is selected and a signal
          is sent.
        - If ``messages`` are provided, the method iterates through user messages and checks for matches
          against the search terms. If a match is found, the plugin is selected and a signal is sent.

        Signals:

            - ``plugin_selected`` is sent when the plugin is selected via either input text or messages.

        :param user: The user for whom selection is being evaluated.
        :type user: User
        :param input_text: Optional input text to check for search term matches.
        :type input_text: Optional[str]
        :param messages: Optional list of message dictionaries to check for search term matches.
        :type messages: Optional[list[SmarterThreadMessage]]
        :return: True if the plugin is selected, False otherwise.
        :rtype: bool

        .. note::

            This method requires the plugin to be ready. If the plugin is not ready, it will return False.
            The method also updates the internal ``_selected`` state when a match is found.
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
        if not waffle.switch_is_active(SmarterWaffleSwitches.ENABLE_PLUGIN_THESAURUS_MATCHING):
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
        :return: The customized list of messages.
        :rtype: list[dict]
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
