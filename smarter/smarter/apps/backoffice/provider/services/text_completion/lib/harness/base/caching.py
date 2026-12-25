"""
Answer the first message of a conversation from the cache, and cache its answer.

Many people open an LLMClient with the same question, e.g. one of its example prompts, and the LLM answers it the
same way each time. :class:`PromptCacheMixin` saves that answer, so that the next person who asks it gets it at once,
without a request to the LLM provider and without a charge for its tokens.

Only the first message of a conversation is cached: every later answer depends on what was said before it. And only
an answer that is the same for everyone is cached. A tool call can make it personal, e.g. a SQL query of the
person's own records, or a fact that the LLM remembers about this visitor, so each tool call's toolkit says whether
its result may be cached (:meth:`PromptCacheMixin.tool_call_is_cacheable`), and one that may not keeps the whole
answer out of the cache. An answer that the LLM didn't finish is never cached.

The harness looks the answer up while it prepares the prompt (:meth:`PromptCacheMixin.handle_prompt_cache_lookup`),
which raises :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache.PromptCacheHit` on a
hit, and stores it once the prompt is answered (:meth:`PromptCacheMixin.handle_prompt_cache_store`). The cache key and
its storage are in :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache`.
"""

from typing import TYPE_CHECKING, Optional

from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.llmtool.end_user import current_end_user_key
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer
from smarter.apps.backoffice.prompt.content_choices import content_choices_shown
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.signals import prompt_cache_hit, prompt_cache_stored
from smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache import (
    PromptCacheHit,
    PromptCacheKey,
    cache_prompt_response,
    claim_first_message,
    get_cached_prompt_response,
    message_digest,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import role_of
from smarter.apps.backoffice.visitor.memories import current_visitor_memories
from smarter.apps.backoffice.visitor.personalization import current_visitor_profile
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys

from .const import (
    should_log,
)
from .toolkits import (
    ToolkitsMixin,
)

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.models import LLMClient

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class PromptCacheMixin(ToolkitsMixin):
    """
    Answer the first message of a conversation from the cache, when its answer is cached, and cache it otherwise.

    Only the first message of a conversation is cached, and only when every tool that it called can
    be cached. See :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache`.
    """

    prompt_cache_key: Optional[PromptCacheKey] = None
    """The cache key of the current prompt, if it is the first message of a conversation.

    See :meth:`handle_prompt_cache_lookup`.
    """

    prompt_cacheable: bool = False
    """Whether the current prompt's answer may be cached.

    A tool call that may change something clears it.
    """

    def first_message_cache_key(self) -> Optional[PromptCacheKey]:
        """
        Return the cache key of the prompt, if its answer may be cached.

        Only the first message of a conversation is cached, because the answers to later
        messages depend on the conversation. See
        :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache`.

        :returns: The key, or None if the prompt is not the conversation's first message, the cache is disabled,
            the message has files, or the visitor has a profile, or is remembered.
        """
        if not smarter_settings.subsystem_cache_prompt_response_expiration:
            return None
        profile = current_visitor_profile()
        if profile is not None and not profile.is_empty():
            # the answer to a profiled visitor is meant for them alone. See smarter.apps.backoffice.visitor.personalization.
            logger.debug("the visitor has a profile: their first message is not answered from the cache")
            return None
        if current_visitor_memories() is not None:
            # the LLM may save a fact from the message, or answer it from what it remembers. See smarter.apps.backoffice.visitor.memories.
            logger.debug("the LLMClient remembers the visitor: their first message is not answered from the cache")
            return None
        if self.attachments:
            # the answer is about the person's own files.
            return None
        llmclient = getattr(self.prompt, "llmclient", None)
        if llmclient is None or not self.input_text or not isinstance(self.messages, list):
            return None
        user_messages = [message for message in self.messages if role_of(message) == OpenAIMessageKeys.USER_MESSAGE_KEY]
        if len(user_messages) != 1:
            return None
        if not isinstance(self.prompt, Prompt) or not claim_first_message(self.prompt.pk):
            # a later message, sent before the conversation's history was saved.
            return None
        return PromptCacheKey(
            llmclient_id=llmclient.pk,
            llmclient_updated_at=llmclient.updated_at.isoformat() if llmclient.updated_at else "",
            provider=str(self.provider_name or ""),
            model=str(self.model or ""),
            temperature=float(self.temperature or 0),
            max_completion_tokens=int(self.max_completion_tokens or 0),
            message=message_digest(self.input_text),
            user_key=self.prompt_cache_user_key(llmclient),
            content_choices=content_choices_shown(),
        )

    def prompt_cache_user_key(self, llmclient: "LLMClient") -> str:
        """
        Return the part of the prompt's cache key that stands for the chat's signed-in user.

        Everyone shares the cached answers of an LLMClient whose tools don't know who the user is. If one may, e.g. it
        looks up the user's grades, then each signed-in user has cached answers of their own.

        :param llmclient: The prompt's LLMClient.
        :returns: The user's key, or an empty string for an anonymous session, or an answer that everyone may share.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import (
            LLMClientExtensions,
            LLMClientMCPClients,
        )

        user_key = current_end_user_key()
        if not user_key:
            return ""
        if any(plugin.uses_end_user for plugin in self.plugins or []):
            return user_key
        if any(mcpclient.send_user_id for mcpclient in LLMClientMCPClients.mcpclients_for(llmclient)):
            return user_key
        # any Extension's tool can read the user's id.
        if LLMClientExtensions.extensions_for(llmclient):
            return user_key
        return ""

    def handle_prompt_cache_lookup(self) -> None:
        """
        Answer the first message of a conversation from the cache, if its answer is cached.

        Otherwise, remember the prompt's cache key, so that :meth:`handle_prompt_cache_store`
        can cache its answer.

        :raises PromptCacheHit: If the answer is cached.
        """
        self.prompt_cache_key = self.first_message_cache_key()
        self.prompt_cacheable = self.prompt_cache_key is not None
        if self.prompt_cache_key is None:
            return
        cached = get_cached_prompt_response(self.prompt_cache_key)
        if cached is not None:
            prompt_cache_hit.send(sender=self.handle_prompt_cache_lookup, prompt=self.prompt)
            raise PromptCacheHit(cached)

    def handle_prompt_cache_store(self, response: Optional[ChatCompletion]) -> None:
        """
        Cache the answer to the first message of a conversation, if everything that it used can be cached.

        The answer is not cached if a tool call made the prompt uncacheable (see
        :meth:`tool_call_is_cacheable`), or if the LLM did not finish its answer.

        :param response: The LLM's final answer, after the output guardrails.
        """
        if not self.prompt_cacheable or self.prompt_cache_key is None or response is None:
            return
        if not response.choices or response.choices[0].finish_reason != "stop":
            return
        cache_prompt_response(self.prompt_cache_key, response)
        prompt_cache_stored.send(sender=self.handle_prompt_cache_store, prompt=self.prompt)

    def tool_call_is_cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return whether a tool call leaves the prompt's answer cacheable.

        A call is cacheable if its own result is cached, or could be: a cacheable MCP tool or
        resource read (one that only reads, from anything but the staff-only endpoint of this
        platform's MCPServer), an extension tool that sets ``cache_ttl``, or a plugin, whose remote
        calls are cached, unless it is an ApiPlugin that sends anything but GET, or a plugin whose
        results belong to one chat session (``answer_is_cacheable``), e.g. a FileLibraryPlugin. A call that
        returned nothing, or an error by :func:`~smarter.lib.cache.tool_results.is_error_result`,
        such as a budget refusal, is not. Each toolkit decides for its own tools
        (see :meth:`~.base.tools.ToolCallDispatcher.cacheable`).

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: True if the prompt's answer may still be cached.
        """
        dispatcher = self.tool_dispatcher()
        return dispatcher.cacheable(function_name, result)
