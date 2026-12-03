"""Answer the first message of a conversation from the cache, and cache its answer."""

from typing import Optional

from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.llmtool.plugin.base import PluginBase
from smarter.apps.prompt.models import Prompt
from smarter.apps.provider.services.text_completion.const import OpenAIMessageKeys
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    should_log,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.toolkits import (
    ToolkitsMixin,
)
from smarter.apps.provider.services.text_completion.lib.prompt_cache import (
    PromptCacheHit,
    PromptCacheKey,
    cache_prompt_response,
    claim_first_message,
    get_cached_prompt_response,
    message_digest,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.cache.tool_results import is_error_result
from smarter.lib.logging import WaffleSwitchedLoggerWrapper

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)


class PromptCacheMixin(ToolkitsMixin):
    """
    Answer the first message of a conversation from the cache, when its answer is cached, and cache it otherwise.

    Only the first message of a conversation is cached, and only when every tool that it called can
    be cached. See :mod:`~smarter.apps.provider.services.text_completion.lib.prompt_cache`.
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
        :mod:`~smarter.apps.provider.services.text_completion.lib.prompt_cache`.

        :returns: The key, or None if the prompt is not the conversation's first message,
            or the cache is disabled.
        """
        if not smarter_settings.subsystem_cache_prompt_response_expiration:
            return None
        llmclient = getattr(self.prompt, "llmclient", None)
        if llmclient is None or not self.input_text or not isinstance(self.messages, list):
            return None
        user_messages = [
            message
            for message in self.messages
            if isinstance(message, dict)
            and message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.USER_MESSAGE_KEY
        ]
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
        )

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

    def tool_call_is_cacheable(
        self, function_name: str, function_response: object, plugin: Optional[PluginBase]
    ) -> bool:
        """
        Return whether a tool call leaves the prompt's answer cacheable.

        A call is cacheable if its own result is cached, or could be: a cacheable MCP tool or
        resource read (one that only reads, from anything but the staff-only endpoint of this
        platform's MCPServer), an extension tool that sets ``cache_ttl``, or a plugin, whose remote
        calls are cached, unless it is an ApiPlugin that sends anything but GET. A call that
        returned nothing, or an error by :func:`~smarter.lib.cache.tool_results.is_error_result`,
        such as a budget refusal, is not.

        :param function_name: The function that the LLM called.
        :param function_response: The function's result.
        :param plugin: The plugin that answered the call, if any.
        :returns: True if the prompt's answer may still be cached.
        """
        if function_response in (None, "") or is_error_result(function_response):  # type: ignore[arg-type]
            return False
        if self.extension_toolkit is not None and self.extension_toolkit.is_extension_function(function_name):
            extension_function = self.extension_toolkit.functions[function_name]
            return extension_function.tool.cache_ttl > 0
        if self.mcp_toolkit is not None and self.mcp_toolkit.is_mcp_function(function_name):
            mcp_function = self.mcp_toolkit.functions[function_name]
            return mcp_function.cacheable and bool(mcp_function.mcpclient.cache_ttl)
        if plugin is not None:
            method = getattr(plugin.plugin_data, "method", None)
            return not method or str(method).upper() == "GET"
        return False
