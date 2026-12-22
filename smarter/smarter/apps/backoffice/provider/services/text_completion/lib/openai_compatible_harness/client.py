# pylint: disable=W0602
"""The harness that runs prompts against OpenAI-compatible text completion APIs."""

import time
import traceback
from http import HTTPStatus
from typing import Literal, Optional, Union, cast

import openai
from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCallUnion,
)
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.guardrail.services import (
    GuardrailBlockedError,
)
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiToolDecision
from smarter.apps.backoffice.prompt.experiments import SessionSettings, session_settings
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.signals import (
    chat_response_failure,
    prompt_finished,
    prompt_started,
)
from smarter.apps.backoffice.provider.egress import configure_openai_module
from smarter.apps.backoffice.provider.services.text_completion.lib.budgets import (
    prompt_budget_resources,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.exception_map import (
    exception_status_and_message,
    provider_error_status_and_message,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.completions import (
    CompletionsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.const import (
    OPENAI_TOOL_CHOICE,
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.guardrails import (
    GuardrailsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interviews import (
    InterviewTurn,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.request_response import (
    RequestResponseMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.side_by_side import (
    SideBySideMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache import (
    PromptCacheHit,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.protocols import (
    SmarterChatCompletionResponseType,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    marked,
    tool_rounds_since_user,
)
from smarter.apps.backoffice.provider.services.text_completion.utils import (
    get_content_for_role,
    http_response_factory,
)
from smarter.apps.core.account.models import (
    SmarterBudgetExceededError,
    UserProfile,
    charge_authorization,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import (
    SmarterConfigurationError,
    SmarterValueError,
)
from smarter.lib import json, logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    reply_message,
    user_message,
)
from smarter.lib.typing import SmarterDictType, required

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)


class OpenAICompatibleHarness(SideBySideMixin, RequestResponseMixin, CompletionsMixin, GuardrailsMixin):
    """
    The harness that runs prompts against OpenAI-compatible text completion APIs.

    A harness is the code around the LLM: it prepares each request, offers the LLM its tools, runs
    the tool calls it asks for, applies guardrails and budgets, and records and charges the result.
    This class enables seamless integration with any vendor or service
    that implements the OpenAI prompt completion API, including both OpenAI and third-party providers
    that adhere to the same protocol and message formats.

    **Key Features:**

        - Supports OpenAI's prompt completion API and compatible alternatives.
        - Handles message formatting, tool calls, plugin integration, and billing.
        - Manages multi-step prompt completion workflows, including tool and plugin responses.
        - Provides hooks for plugin selection, function registration, and error handling.

    **Usage:**

        Inherit from this class to implement a harness that communicates with any OpenAI-compatible API endpoint.
        This class is suitable for use cases where you want to support multiple LLM vendors with a unified interface.

    **Example:**

        .. code-block:: python

            class MyProvider(OpenAICompatibleHarness):
                pass

            provider = MyProvider()
            response = provider.harness(user_profile, prompt, data)

    .. seealso::
        - https://developers.openai.com/api/reference/overview/prompt
        - :class:`SmarterChatProviderBase`
    """

    #: The prompt settings that answer the session: its LLMClient's, with the changes of its A/B test's variant, if
    #: it has one. See :mod:`smarter.apps.backoffice.prompt.experiments`.
    session_settings: Optional[SessionSettings] = None

    def authorize_budgets(self) -> None:
        """
        Check the budgets of everything that a prompt completion is charged to, before calling the LLM.

        The user is :attr:`billed_user_profile`: the LLMClient's owner, or in the web console's
        workbench, the person who is prompting.

        :raises SmarterBudgetExceededError: if a budget's resource lock forbids charges to the provider,
            the llmclient, the user, their account, or the Smarter API key that authenticated the prompt.
        """
        resources = prompt_budget_resources(
            provider=getattr(self, "provider", None),
            llmclient=getattr(self.prompt, "llmclient", None),
            billed_user_profile=self.billed_user_profile,
            smarter_api_key=self.smarter_api_key,
        )
        locators = [resource.record_locator for resource in resources]
        charge_authorization(locators, self.__class__.__name__)

    def begin_prompt(
        self,
        user_profile: UserProfile,
        prompt: Prompt,
        data: Union[SmarterDictType, list],
        plugins: Optional[list[PluginBase]],
        prompting_user_profile: Optional[UserProfile],
        smarter_api_key: Optional[SmarterAuthToken] = None,
    ) -> None:
        """
        Reset the client's state for a new prompt, and send the ``prompt_started`` signal.

        The session's own profile, ``prompt.user_profile``, replaces ``user_profile``. See
        :meth:`harness` for the parameters.

        :raises SmarterValueError: If ``prompt`` is not a :class:`Prompt`.
        """
        plugins_list = [plugin.name for plugin in plugins] if plugins else []
        logger.debug(
            "called with user_profile=%s, prompt=%s, plugins=%s",
            user_profile,
            prompt,
            plugins_list,
        )
        self._chat = prompt
        self.user_profile = user_profile
        if prompt and prompt.user_profile:
            self._user_profile = prompt.user_profile
            self._account = prompt.user_profile.account
            self._user = prompt.user_profile.user
            logger.debug(
                "reinitialized user_profile from prompt: %s, user_profile: %s",
                prompt,
                self._user_profile,
            )
        # the owner pays, except for a prompt from the workbench, whose user pays.
        self.prompting_user_profile = prompting_user_profile
        # the key that authenticated the prompt, if any, is charged too.
        self.smarter_api_key = smarter_api_key
        self.data = data  # type: ignore[assignment]
        self.plugins = plugins
        self.prompt_cache_key = None
        self.prompt_cacheable = False
        self.confirmation = None
        self.content_choice = None
        self.answered_choice = None
        self.session_settings = None
        self.side_by_side = None

        prompt_started.send(sender=self.harness, prompt=self.prompt, data=self.data)
        self.iteration = 1
        # a custom Provider's host is called through the tool worker (ADR-038): see smarter.apps.backoffice.provider.egress.
        configure_openai_module(self.base_url, self.api_key)

        if not isinstance(self.prompt, Prompt):
            raise SmarterValueError(
                f"{self.formatted_class_name}: prompt must be an instance of Prompt, got {type(self.prompt)}"
            )

    def prepare_settings(self) -> None:
        """
        Check the prompt's budgets, and read its LLMClient's model settings.

        :raises SmarterBudgetExceededError: If a budget forbids charges to the prompt.
        :raises SmarterValueError: If the request has no data.
        """
        self.validate()
        self.authorize_budgets()
        self.model_warnings = set()
        # begin_prompt() checked that the prompt is set.
        prompt = required(self.prompt, "prompt")
        llmclient = prompt.llmclient
        # the LLMClient's settings, with the changes of the variant of its A/B test that answers the session.
        settings = session_settings(prompt)
        self.session_settings = settings
        self.model = settings.model or self.default_model
        # a temperature of 0 is a setting, not a missing one.
        self.temperature = self.default_temperature
        if settings.temperature is not None:
            self.temperature = settings.temperature
        self.reasoning_effort = llmclient.default_reasoning_effort or None
        self.max_completion_tokens = settings.max_tokens or self.default_max_tokens
        if not self.data:
            raise SmarterValueError(f"{self.formatted_class_name}: data is required")

    def stored_thread(self) -> list[SmarterThreadMessage]:
        """
        Return the session's stored thread, whose messages the chat already has.

        They are stored as the last prompt left them, marked as new. Without the marks, a prompt that fails before its
        first request returns only its own error. An answer that the person preferred to the control's, in a
        side-by-side A/B test's pair, is the one that the thread keeps.

        :returns: The messages, or an empty list for a new session.
        """
        history = cast(list[SmarterThreadMessage], self.db_message_history or [])
        thread = [marked(message, False) for message in history]
        thread = self.with_picked_answers(thread)
        return thread

    def prepare_prompt(self) -> None:
        """
        Prepare the prompt's first request: its settings, its messages, its guardrails and its tools.

        :raises SmarterBudgetExceededError: If a budget forbids charges to the prompt.
        :raises GuardrailBlockedError: If an input guardrail blocks the user's message.
        :raises PromptCacheHit: If the answer to the conversation's first message is cached.
        :raises SmarterValueError: If the request has no data.
        """
        self.prepare_settings()
        data = required(self.data, "data")
        answer = self.requested_answer()
        self.input_text = self.get_input_text_prompt(data=data)
        self.request_meta_data = self.request_meta_data_factory()

        # initialize the message history from the persisted
        # message history in the database, if it exists,
        # and append the user_profile's message.
        #
        # using the persisted message history ensures that the prompt
        # provider has a consistent view of the conversation history
        # and that system and meta messages are preserved in their
        # original form and order.
        self.messages = self.stored_thread()
        # an Interview's step that waits is answered by Smarter, not by the LLM: see handle_interview().
        interviewing = self.interview_waits()
        if answer is not None and not interviewing:
            # the message says in words what the person picked. The LLM's question gets the answer itself.
            self.answer_content_choice(answer)
        if self.messages:
            # a new message answers the tool calls that wait for the user: they are declined.
            self.decline_pending_tool_calls()
            self.append_message(user_message(self.input_text))
        else:
            # new thread with no history, so we initialize it with the
            # llmclient's system role and introduction, and the client's
            # latest user message. A system message, or earlier turns, that
            # the client sent are dropped: the guardrails scan only the
            # latest user message. See get_message_thread().
            self.messages = self.get_message_thread(data=data)

        # run the llmclient's input guardrails on the user's message. A block raises
        # GuardrailBlockedError, which harness() answers with the guardrail's message.
        self.handle_input_guardrails()
        if interviewing:
            # raises InterviewTurn, which harness() answers with Smarter's reply, unless the LLM answers.
            self.handle_interview(answer)
        elif answer is not None:
            self.save_content_choice_answer(answer)

        # the answer to the first message of a conversation may be cached. A hit raises
        # PromptCacheHit, which harness() answers with the cached answer.
        self.handle_prompt_cache_lookup()

        self.prepare_tools()

    def prepare_resumed_prompt(self) -> None:
        """
        Prepare a prompt that answers the tool call that the session's last prompt paused for.

        The thread is the session's stored history, which ends with the call. Its last user message,
        which the input guardrails screened when it was sent, selects the plugins again.

        :raises SmarterBudgetExceededError: If a budget forbids charges to the prompt.
        :raises SmarterValueError: If the session has no history.
        """
        self.prepare_settings()
        thread = self.stored_thread()
        if not thread:
            raise SmarterValueError("Nothing waits for your confirmation in this session.")
        self.messages = thread
        self.input_text = get_content_for_role(thread, OpenAIMessageKeys.USER_MESSAGE_KEY) or ""
        self.request_meta_data = self.request_meta_data_factory()
        # the rest of the round, and the LLM's answer, are screened as they are in any other prompt.
        self.load_guardrails()
        self.prepare_tools()

    def prepare_tools(self) -> None:
        """Offer the LLM the tools of the LLMClient's plugins, MCP servers, extensions, Vectorsearches and questions."""
        self.offer_resource_tools(self.input_text or "")

        # an order Interview's cart step offers the cart's tools while it waits.
        self.handle_cart()

        # add the tools with which the LLM asks the user to pick from options
        self.handle_content_choices()

        self.prep_first_request()

        # after prep_first_request(), which marks every earlier message as one that the chat already has.
        self.report_signed_in_only_tools()

    def completion_kwargs(self, offer_tools: bool) -> SmarterDictType:
        """
        Return the keyword arguments of a request to ``openai.chat.completions.create()``.

        :param offer_tools: Whether the request offers the LLM the prompt's tools.
        :returns: The request's model, messages, temperature, maximum completion tokens and
            reasoning effort, and its tools and tool choice when it offers them.
        """
        kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: self.openai_messages,
            _InternalKeys.TEMPERATURE_KEY: self.temperature,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: self.max_completion_tokens,
        }
        reasoning_effort = getattr(self, "reasoning_effort", None)
        if reasoning_effort:
            kwargs[_InternalKeys.REASONING_EFFORT_KEY] = reasoning_effort
        if offer_tools:
            # tool_choice is only provided with tools, otherwise OpenAI's api answers 400:
            # 'Invalid value 'tool_choice' is only allowed when 'tools' are specified.'
            kwargs[_InternalKeys.TOOLS_KEY] = self.tools
            kwargs[_InternalKeys.TOOL_CHOICE] = OPENAI_TOOL_CHOICE
        return kwargs

    def send_first_request(self) -> ChatCompletionMessage:
        """
        Send the prompt's first request, then charge and record its response.

        A response without tool calls is the final answer, so the output guardrails run on it.

        :returns: The response's message, whose ``tool_calls`` are answered by :meth:`run_tool_rounds`.
        :raises SmarterValueError: If the response is not a ChatCompletion.
        """
        completions_kwargs = self.completion_kwargs(offer_tools=bool(self.tools))
        # only the first request is pruned: a tool round sends its settings as they are.
        completions_kwargs = self.prune_empty_values(completions_kwargs)
        logger.debug(
            "openai.chat.completions.create() completions_kwargs: %s",
            completions_kwargs,
        )

        first_response = self.create_first_completion(completions_kwargs)
        if not isinstance(first_response, ChatCompletion):
            raise SmarterValueError(
                f"{self.formatted_class_name}: first_response must be a ChatCompletion, got {type(first_response)}"
            )
        if first_response.choices and first_response.choices[0].message.tool_calls is None:
            # this is the final response, so the output guardrails run on it
            first_response = self.handle_output_guardrails(first_response)
        self.first_response = first_response
        self.handle_response()
        self.append_openai_response(first_response)
        response_message = first_response.choices[0].message
        if not isinstance(response_message, ChatCompletionMessage):
            raise SmarterValueError(
                f"{self.formatted_class_name}: response_message must be a ChatCompletionMessage, got {type(response_message)}"
            )
        return response_message

    def check_request_settings(self) -> None:
        """
        Check the types of the settings that each tool round's request sends.

        :raises SmarterConfigurationError: If the model, messages, temperature or maximum
            completion tokens has the wrong type.
        """
        if not isinstance(self.model, str):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: model must be a string, got {type(self.model)}"
            )
        if not isinstance(self.openai_messages, list):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: openai_messages must be a list, got {type(self.openai_messages)}"
            )
        if not isinstance(self.temperature, (float, int)):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: temperature must be a float or int, got {type(self.temperature)}"
            )
        if not isinstance(self.max_completion_tokens, int):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: max_completion_tokens must be an int, got {type(self.max_completion_tokens)}"
            )

    def run_tool_rounds(self, tool_calls: list[ChatCompletionMessageToolCallUnion], tool_rounds: int = 1) -> None:
        """
        Answer the LLM's tool calls, and send their results back, until the LLM answers without calling a tool.

        The LLM may call more tools, e.g. an image search with the place that a forecast named,
        until ``smarter_settings.max_tool_rounds`` requests have offered them. The last request
        doesn't offer them, so that the LLM answers.

        A call that waits for the user pauses the prompt: one that they must allow (see
        :class:`~.confirmations.ConfirmationsMixin`), whose answer continues it, or a question (see
        :class:`~.content_choices.ContentChoicesMixin`), which their next message answers.

        :param tool_calls: The tool calls of the first response, or none, for a prompt that continues
            a paused one, whose calls are answered.
        :param tool_rounds: How many requests offered tools so far.
        :raises SmarterValueError: If a response is not a ChatCompletion.
        """
        logger.debug(
            "%s tool calls detected, preparing second request",
            len(tool_calls),
        )
        self.iteration = 2
        if self.serialized_tool_calls is None:
            self.serialized_tool_calls = []

        while True:
            answered = self.answer_tool_calls(tool_calls or [])
            if not answered:
                # a call waits for the user, so the prompt pauses.
                return
            # a checkout ends an order's cart step, and raises InterviewTurn with the step that follows it.
            self.after_cart_calls()

            self.prep_second_request()
            self.check_request_settings()
            offer_tools = bool(self.tools) and tool_rounds < smarter_settings.max_tool_rounds
            completions_kwargs = self.completion_kwargs(offer_tools)
            if offer_tools:
                response = self.create_first_completion(completions_kwargs)
            else:
                response = self.create_completion(completions_kwargs)
            if not isinstance(response, ChatCompletion):
                raise SmarterValueError(
                    f"{self.formatted_class_name}: second_response must be a ChatCompletion, got {type(response)}"
                )
            self.second_response = response
            message = response.choices[0].message if response.choices else None
            if offer_tools and message is not None and message.tool_calls:
                # another round: charge and record this response, then answer its tool calls.
                self.handle_response()
                self.append_openai_response(response)
                tool_calls = message.tool_calls
                tool_rounds += 1
                self.iteration += 1
                logger.debug(
                    "%s more tool calls in round %s",
                    len(tool_calls),
                    tool_rounds,
                )
                continue
            # the final answer. Note that it is recorded before it is charged, the reverse of a
            # tool round's order above.
            response = self.handle_output_guardrails(response)
            self.second_response = response
            self.append_openai_response(response)
            self.handle_response()
            break

    def continue_prompt(self, decision: PromptChatApiToolDecision) -> None:
        """
        Continue the prompt that the session's last prompt paused, with the user's answer to its tool call.

        :param decision: The user's answer.
        """
        answered = self.resume_tool_round(decision)
        if answered:
            # the LLM's request for tools was sent and charged by the paused prompt.
            thread = required(self.messages, "messages")
            tool_rounds = tool_rounds_since_user(thread)
            self.run_tool_rounds([], tool_rounds=max(tool_rounds, 1))
            return
        # another call of the round waits, and the LLM was not called: the response says so.
        if self.content_choice is not None:
            paused = self.local_completion("answer_required", "Waiting for you to answer a question.", "stop")
        else:
            content = "Waiting for you to allow or deny a tool call."
            paused = self.local_completion("confirmation_required", content, "stop")
        self.first_response = paused
        self.first_iteration[_InternalKeys.RESPONSE_KEY] = json.loads(paused.model_dump_json())

    def final_response(self) -> Optional[ChatCompletion]:
        """
        Return the prompt's last response: the first, or the last tool round's.

        :returns: The response, or None if there is none.
        """
        if self.iteration >= 2:
            return self.second_response
        return self.first_response

    def local_completion(
        self, response_id: str, content: str, finish_reason: Literal["stop", "content_filter"]
    ) -> ChatCompletion:
        """
        Return a response that Smarter writes itself, when the LLM is not called or failed.

        It uses no tokens, and its ``system_fingerprint`` is its id and the time it was written.

        :param response_id: The response's id, e.g. ``guardrail_blocked``, ``budget_exceeded`` or
            ``error_response``.
        :param content: The assistant's message, e.g. the guardrail's or the error's.
        :param finish_reason: ``content_filter`` for a guardrail's block, ``stop`` otherwise.
        :returns: The response.
        """
        created_time = int(time.time())
        message = reply_message(content)
        choice = Choice(message=message, finish_reason=finish_reason, index=0)
        usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
        completion = ChatCompletion(
            id=response_id,
            model=self.model or "unknown",
            choices=[choice],
            usage=usage,
            system_fingerprint=f"{response_id}_{created_time}",
            created=created_time,
            object="chat.completion",
        )
        return completion

    def answer_without_llm(self, response: ChatCompletion) -> None:
        """
        Answer the prompt with a response that the LLM didn't write: a cached one, or a guardrail's or a budget's.

        It is the prompt's final response. After rounds of tool calls, e.g. when the LLM checked out an Interview's cart,
        it replaces the last round's response, which :meth:`handle_completion` would otherwise return: the LLM's tool
        calls, with no text.

        :param response: The response.
        """
        tool_rounds_ran = self.iteration >= 2
        if tool_rounds_ran:
            self.second_response = response
        else:
            self.iteration = 1
            self.first_response = response
        self.handle_response()
        self.append_openai_response(response)

    def handle_prompt_failure(self, e: Exception, error_message: str, client_error: bool = False) -> None:
        """
        Answer a prompt that failed with an error response, and send the ``chat_response_failure`` signal.

        Called from :meth:`harness`'s ``except`` blocks, so that the signal carries the stack trace.
        An error is kept in the message history, so that the prompt engineer's workbench can display it.

        :param e: The exception that the prompt raised.
        :param error_message: The error's message, for the response: the LLM provider's own, or Smarter's.
        :param client_error: Whether the failure is the request's error, e.g. the LLM provider's 4xx,
            which the signal's receiver logs as one warning, without the stack trace.
        """
        stack_trace = traceback.format_exc()
        chat_response_failure.send(
            sender=self.harness,
            iteration=self.iteration,
            prompt=self.prompt,
            request_meta_data=self.request_meta_data,
            exception=e,
            first_iteration=self.first_iteration,
            second_iteration=self.second_iteration,
            messages=self.messages,
            stack_trace=stack_trace,
            client_error=client_error,
        )
        self.first_response = self.local_completion("error_response", error_message, "stop")
        self.handle_response()
        self.append_openai_error_response(self.first_response, e)

    def finish_prompt(
        self, error_status: Optional[int], error_message: Optional[str]
    ) -> SmarterChatCompletionResponseType:
        """
        Format the prompt's response, and send the ``prompt_finished`` signal.

        :param error_status: The HTTP status of the prompt's error, if it failed.
        :param error_message: The prompt's error message, if it failed.
        :returns: The HTTP response: the LLM's answer, or the error, with its own status, and the
            answer.
        :raises SmarterValueError: If the response is not a dictionary.
        """
        completion = self.handle_completion()
        # a message that a step changed in place, after the last message was added, is saved now.
        self.save_thread_changes(self.messages)

        prompt_finished.send(
            sender=self.harness,
            prompt=self.prompt,
            request=self.first_iteration.get(_InternalKeys.REQUEST_KEY),
            response=completion,
            messages=self.messages,
        )
        if error_status is not None and error_status != HTTPStatus.OK.value:
            retval = http_response_factory(
                status=error_status,
                body={"error": {"status": error_status, "message": error_message}, "response": completion},
            )
        else:
            retval = http_response_factory(status=HTTPStatus.OK, body=completion)
        if not isinstance(retval, dict):
            raise SmarterValueError(
                f"{self.formatted_class_name}: http_response_factory() should have returned a dictionary, but instead returned {type(retval)}"
            )
        return retval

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
        Process a prompt prompt request and invoke the appropriate OpenAI-compatible API endpoint.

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
            if decision is None:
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

        # the LLM provider rejected or failed the request, e.g. a 400 for a model that doesn't exist,
        # a rate limit, or a timeout: the client gets the provider's own status and message.
        except openai.OpenAIError as e:
            error_status, error_message = provider_error_status_and_message(e)
            # a 4xx, e.g. a model that doesn't exist, is the request's error, not Smarter's.
            is_client_error = HTTPStatus.BAD_REQUEST.value <= error_status < HTTPStatus.INTERNAL_SERVER_ERROR.value
            self.handle_prompt_failure(e, error_message, client_error=is_client_error)

        # anything else that went wrong is Smarter's own error
        # pylint: disable=broad-exception-caught
        except Exception as e:
            error_status, error_message = exception_status_and_message(e)
            # logged whatever the prompt logging switch says: this is a bug, not the provider's error.
            # The message is the one the client gets, not the exception, which may hold the request's data.
            prompt_id = getattr(self.prompt, "pk", None)
            base_logger.error(
                "prompt %s raised an unexpected %s: %s",
                prompt_id,
                type(e).__name__,
                error_message or "unknown",
            )
            self.handle_prompt_failure(e, error_message)

        # done! for better or worse.
        retval = self.finish_prompt(error_status, error_message)
        return retval
