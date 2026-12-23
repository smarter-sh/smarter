"""
The harness: the code that takes one prompt of a chat session from the person's message to the LLM's answer.

Every prompt that Smarter sends an LLM runs here, whoever sends it and whatever the provider: a message typed into
Smarter Chat on a deployed LLMClient, the web console's workbench, or the chat api. The chat api's view asks
:func:`~smarter.apps.backoffice.provider.services.text_completion.providers.OpenAICompatibleClientFactory.get_smarter_harness`
for a handler, which builds a :class:`SmarterHarness` for the LLMClient's Provider and calls its
:meth:`~SmarterHarness.harness` once, with the person's message.

:meth:`~SmarterHarness.harness` runs the prompt's lifecycle, in this order:

1. **Begin.** Reset the harness's state for the new prompt, and send the ``prompt_started`` signal
   (:meth:`~.lifecycle.begin.BeginPromptMixin.begin_prompt`).
2. **Prepare.** Read the LLMClient's settings (or its A/B test variant's) and the session's saved thread, check that
   every budget allows the prompt, add the person's message to the thread, run the input guardrails on it, look up
   a cached answer, give the LLMClient's Interview its turn, and choose the tools to offer the LLM: the LLMClient's
   plugins, MCP servers, Extensions and Vectorsearches (:meth:`~.lifecycle.prepare.PreparePromptMixin.prepare_prompt`).
3. **Ask the LLM.** Send the thread to the Provider. An answer without tool calls is the final one, and the output
   guardrails run on it (:meth:`~.lifecycle.llm_requests.LLMRequestsMixin.send_first_request`).
4. **Answer its tool calls.** Run each tool that the LLM calls, add the results to the thread and ask again, until
   it answers in text or reaches the tool-round limit (:meth:`~.lifecycle.llm_requests.LLMRequestsMixin.run_tool_rounds`). A tool call that
   needs the person's approval pauses the prompt, and the next prompt resumes it
   (:meth:`~.lifecycle.llm_requests.LLMRequestsMixin.continue_prompt`). A tool call that needs an approver pauses
   it until a worker continues it with the approver's decision; meanwhile the session's prompts are answered with
   the request that waits (:meth:`~.lifecycle.llm_requests.LLMRequestsMixin.answer_while_approval_waits`).
5. **Finish.** Charge every resource, save the thread's changes, and return the answer as the chat api's response
   (:meth:`~.lifecycle.finish.FinishPromptMixin.finish_prompt`).

Some prompts end before the LLM is called, and get an answer of Smarter's own instead: a cached answer to the
conversation's first message, the LLMClient's Interview's next step, a message that an input guardrail blocked, or
a budget that is used up. Each is an exception that :meth:`~SmarterHarness.harness` catches. Any other exception,
the provider's or Smarter's, becomes an error response with the provider's status and message, or Smarter's.

The class holds only :meth:`~SmarterHarness.harness`, which runs these steps in order and answers each early exit.
Each step is a mixin of its own, in :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.lifecycle`, each building on the one before it.
They build in turn on the rules that every step uses, in :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base`, each also a mixin of its own: tools, tool
calls, confirmations, guardrails, caching, the Interview, side by side, model quirks and charges. The thread is kept in
OpenAI's Chat Completions types, which are Smarter's own conversation format, and the Provider's
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.ProviderApi` translates each
request into the api that the Provider speaks, e.g. Anthropic's Messages api (ADR-045). So this one harness runs
every provider's prompts, and a new provider's api needs only a new ``ProviderApi``.

The package holds:

- this module: :class:`SmarterHarness`, and the constants and message helpers that the rest of Smarter imports.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.lifecycle`: the steps of a prompt, one mixin each.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base`: the base class of the harness, :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.SmarterHarnessBase`, and the rules that every
  step uses, one mixin each.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai` and :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.anthropic`: the apis of OpenAI's v1/chat/completions and of Anthropic's
  Messages, each a ``ProviderApi`` that sends the harness's requests to a provider that speaks it.
"""

from typing import Optional, Union

from smarter.apps.backoffice.guardrail.services import (
    GuardrailBlockedError,
)
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache import (
    PromptCacheHit,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.protocols import (
    SmarterChatCompletionResponseType,
)
from smarter.apps.core.account.models import (
    SmarterBudgetExceededError,
    UserProfile,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .base.const import (
    BLOCKED_MESSAGE_PLACEHOLDER,
    MARKDOWN_SYSTEM_PROMPT,
    MAX_HISTORY_CHARACTERS,
    MAX_REQUEST_ATTEMPTS,
    OPENAI_TOOL_CHOICE,
    should_log,
)
from .base.interview import (
    InterviewTurn,
)
from .base.messages import add_markdown_system_prompt, provider_messages
from .lifecycle import (
    FinishPromptMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class SmarterHarness(FinishPromptMixin):
    """
    The harness that runs every prompt, for every LLM provider.

    A harness is the code around the LLM: it prepares each request, offers the LLM its tools, runs
    the tool calls it asks for, applies guardrails and budgets, and records and charges the result.
    It is built from one mixin per step and rule of the prompt's lifecycle, each in
    :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base`, and runs the steps in order in
    :meth:`harness`. Its conversations are in OpenAI's Chat Completions types, Smarter's own format, and its Provider's
    :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.ProviderApi` sends each
    request in the Provider's own api (ADR-045).

    **Example:**

        .. code-block:: python

            harness = SmarterHarness(provider=provider, provider_name=provider.name, ...)
            response = harness.harness(user_profile, prompt, data)

    .. seealso::
        - :class:`SmarterHarnessBase`
    """

    def harness(
        self,
        user_profile: UserProfile,
        prompt: Prompt,
        data: Union[SmarterDictType, list],
        plugins: Optional[list[PluginBase]] = None,
        prompting_user_profile: Optional[UserProfile] = None,
        smarter_api_key: Optional[SmarterAuthToken] = None,
    ) -> SmarterChatCompletionResponseType:
        """
        Run one prompt, from the person's message to the LLM's answer, through the Provider's api.

        This method orchestrates the entire prompt completion workflow, including:

        - Validating input and internal state.
        - Initializing or updating the message thread.
        - Answering the first message of a conversation from the cache, when its answer is cached,
          and caching it otherwise. See
          :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache`.
        - Selecting and configuring the tools of the LLMClient's plugins, MCPClients and extensions.
        - Preparing and sending requests to the OpenAI API (or compatible provider).
        - Handling tool calls and plugin responses.
        - Managing billing, logging, and signal dispatch.
        - Returning a formatted HTTP response with the LLM's output and relevant metadata.

        :param user_profile: The LLMClient owner's profile, whose provider, plugins and secrets the
            prompt runs with. The session's own profile, ``prompt.user_profile``, replaces it.
        :type user_profile: UserProfile
        :param prompt: The prompt session instance associated with this request.
        :type prompt: Prompt
        :param data: The request payload, typically containing a session key and a list of message dictionaries.
            Only the latest user message is used: the conversation's history is the session's stored
            history, or for a new session, the LLMClient's system role and introduction. See
            :meth:`get_message_thread`.
        :type data: Union[SmarterDictType, list]

            Example::

                {
                    'session_key': '6f3bdd1981e0cac2de5fdc7afc2fb4e565826473a124153220e9f6bf49bca67b',
                    'messages': [
                        {'role': 'system', 'content': "You are a helpful assistant."},
                        {'role': 'assistant', 'content': "Welcome to Smarter! ..."},
                        {'role': 'smarter', 'content': "Tool call: smarter_plugin_0002({\"inquiry_type\":\"about\"})"},
                        {'role': 'user_profile', 'content': 'Hello, World!'}
                    ]
                }

        :param plugins: A list of plugin instances to be considered for selection and presentation to the LLM.
        :type plugins: Optional[list[PluginBase]]
        :param prompting_user_profile: The profile of the person who prompts from the web console's
            workbench, who is charged for it and whose budgets it must respect. None for any other
            prompt, which is charged to the LLMClient's owner. See :attr:`billed_user_profile`.
        :type prompting_user_profile: Optional[UserProfile]
        :param smarter_api_key: The Smarter API key that authenticated the prompt, which is charged
            too, and whose budgets it must respect. None for a prompt that no key authenticated.
        :type smarter_api_key: Optional[SmarterAuthToken]

        :returns: An HTTP response dictionary (or list) containing the LLM's output, tool call results, and metadata.
        :rtype: SmarterChatCompletionResponseType

        :raises SmarterValueError: If required parameters are missing or invalid.
        :raises SmarterConfigurationError: If there are configuration issues with the provider or plugins.
        :raises SmarterIlligalInvocationError: If the method is invoked in an invalid state.

        .. note::

            This method manages both the initial and any required follow-up LLM requests (e.g., for tool calls).
            It also handles plugin selection logic and ensures that all required signals and billing events are triggered.

        .. seealso::

            :class:`_InternalKeys`
            :class:`PluginBase`
            :class:`ChatCompletion`
            :class:`ChatCompletionMessageToolCall`

        Example usage::

            response = provider.harness(
                prompt=chat_instance,
                data=request_data,
                plugins=[plugin1, plugin2],
                user_profile=current_user
            )
        """
        self.begin_prompt(user_profile, prompt, data, plugins, prompting_user_profile, smarter_api_key)
        # the status and the message of an error, e.g. a 400 from the LLM provider, if any.
        error_status: Optional[int] = None
        error_message: Optional[str] = None
        try:
            decision = self.requested_decision()
            approval = self.pending_approval()
            if approval is not None:
                # a tool call waits for an approver, so the prompt only says so, or cancels it.
                self.answer_while_approval_waits(approval, decision)
            elif decision is None:
                self.prepare_prompt()
                response_message = self.send_first_request()
                if response_message.tool_calls is not None:
                    self.run_tool_rounds(response_message.tool_calls)
                # the LLMClient's side-by-side A/B test may pair the answer with a variant's.
                self.offer_side_by_side()
            else:
                # the user answered the tool call that the session's last prompt paused for.
                self.prepare_resumed_prompt()
                self.continue_prompt(decision)
            self.handle_prompt_cache_store(self.final_response())

        # the answer to the first message of the conversation is cached, so the LLM is not called
        except PromptCacheHit as hit:
            self.answer_without_llm(hit.response)

        # the LLMClient's Interview answers the prompt with its next step, or its result
        except InterviewTurn as turn:
            self.answer_without_llm(turn.response)
            self.record_interview_step()

        # an input guardrail blocked the user's message, so the LLM is not called
        except GuardrailBlockedError as blocked:
            blocked_response = self.local_completion("guardrail_blocked", blocked.message, "content_filter")
            self.answer_without_llm(blocked_response)

        # a budget forbids more charges, so the LLM is not called, and the person is told why.
        except SmarterBudgetExceededError as exceeded:
            exceeded_response = self.local_completion("budget_exceeded", exceeded.message, "stop")
            self.answer_without_llm(exceeded_response)

        # the LLM provider rejected or failed the request, e.g. a 400 for a model that doesn't exist, a rate limit
        # or a timeout, or anything else went wrong, which is Smarter's own error.
        # pylint: disable=broad-exception-caught
        except Exception as e:
            error_status, error_message = self.handle_prompt_exception(e)

        # done! for better or worse.
        retval = self.finish_prompt(error_status, error_message)
        return retval


__all__ = [
    "BLOCKED_MESSAGE_PLACEHOLDER",
    "MARKDOWN_SYSTEM_PROMPT",
    "MAX_HISTORY_CHARACTERS",
    "MAX_REQUEST_ATTEMPTS",
    "OPENAI_TOOL_CHOICE",
    "SmarterHarness",
    "add_markdown_system_prompt",
    "provider_messages",
]
