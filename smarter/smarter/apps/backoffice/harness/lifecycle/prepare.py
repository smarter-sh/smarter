"""
Prepare a prompt's first request: its settings, its thread, its guardrails, its tools.

After :mod:`.begin`, :meth:`~smarter.apps.backoffice.harness.harness.SmarterHarness.harness` prepares the prompt with
:meth:`PreparePromptMixin.prepare_prompt`:

1. read the LLMClient's model settings, or those of the A/B test's variant that answers the session, and check the
   budgets (:meth:`PreparePromptMixin.prepare_settings`);
2. build the thread: the session's saved history and the person's new message, or for a new session, the LLMClient's
   system role and introduction and the person's message (:meth:`PreparePromptMixin.stored_thread`);
3. run the input guardrails on the message, give the LLMClient's Interview its turn, and look up a cached answer;
4. choose the tools to offer the LLM (:meth:`PreparePromptMixin.prepare_tools`): the LLMClient's plugins, MCP servers,
   Extensions and Vectorsearches, an order's cart, the questions with options, and memory.

Step 3 may end the prompt early, by raising an exception that the harness answers itself: a blocked message, the
Interview's next step, or a cached answer. A prompt that answers a paused tool call is prepared by
:meth:`PreparePromptMixin.prepare_resumed_prompt` instead, from the saved thread alone.
"""

from typing import cast

from smarter.apps.backoffice.harness.signals import prompt_prepared
from smarter.apps.backoffice.harness.utils import (
    get_content_for_role,
)
from smarter.apps.backoffice.prompt.experiments import session_settings
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    marked,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import required

from .begin import BeginPromptMixin


class PreparePromptMixin(BeginPromptMixin):
    """
    The step that prepares a prompt's first request: its settings, its thread, its guardrails and its tools.

    The harness calls one of three methods, depending on the prompt:

    - :meth:`prepare_prompt`: an ordinary prompt, with a new message from the person.
    - :meth:`prepare_resumed_prompt`: a prompt that allows or denies the tool call for which the last one paused.
    - :meth:`prepare_waiting_prompt`: a prompt that arrives while a tool call waits for an approver.
    """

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
        history = cast(list[SmarterThreadMessage], self.saved_thread or [])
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
        self.attachments = self.requested_attachments()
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
        # an Interview's step that waits is answered by Smarter, not by the LLM: see PromptInterview.
        interviewing = self.interview.waits()
        if answer is not None and not interviewing:
            # the message says in words what the person picked. The LLM's question gets the answer itself.
            self.answer_content_choice(answer)
        if self.messages:
            # a new message answers the tool calls that wait for the user: they are declined.
            self.decline_pending_tool_calls()
            self.append_message(self.person_message(self.input_text, self.messages or []))
            # The chat displays the person's message when they send it. A prompt that ends before its first
            # request returns the new messages, and would otherwise return this one, displayed twice (issue #1339).
            self.messages[-1] = marked(self.messages[-1], False)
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
            self.interview.answer_prompt(answer)
        elif answer is not None:
            self.save_content_choice_answer(answer)

        # the answer to the first message of a conversation may be cached. A hit raises
        # PromptCacheHit, which harness() answers with the cached answer.
        self.handle_prompt_cache_lookup()

        self.prepare_tools()

    def prepare_resumed_prompt(self) -> None:
        """
        Prepare a prompt that answers the tool call for which the session's last prompt paused.

        The thread is the session's stored history, which ends with the call. Its last user message, which the input
        guardrails screened when it was sent, selects the plugins again.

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
        self.prepare_tools(is_resumed=True)

    def prepare_waiting_prompt(self) -> None:
        """
        Prepare a prompt that arrives while the session's tool call waits for an approver.

        The prompt changes nothing: it is answered by Smarter, without the LLM, from the stored thread, which it
        leaves as it is. See
        :meth:`~smarter.apps.backoffice.harness.lifecycle.llm_requests.LLMRequestsMixin.answer_while_approval_waits`.

        :raises SmarterBudgetExceededError: If a budget forbids charges to the prompt.
        """
        self.prepare_settings()
        thread = self.stored_thread()
        self.messages = thread
        self.input_text = get_content_for_role(thread, OpenAIMessageKeys.USER_MESSAGE_KEY) or ""
        self.request_meta_data = self.request_meta_data_factory()

    def prepare_tools(self, is_resumed: bool = False) -> None:
        """
        Offer the LLM the prompt's tools, and send the ``prompt_prepared`` signal.

        They are the tools of the LLMClient's resources, its questions, and the tools that Smarter answers itself.

        :param is_resumed: Whether the prompt continues one that paused.
        """
        self.offer_resource_tools(self.input_text or "")

        # an order Interview's cart step offers the cart's tools while it waits.
        self.interview.offer_cart_tools()

        # add the tools with which the LLM asks the user to pick from options
        self.handle_content_choices()

        # add the tools that Smarter answers itself: memory, actions (e.g. an email), media, and other LLMClients.
        self.offer_built_in_tools()

        function_names = [str(tool["function"]["name"]) for tool in self.tools or []]
        prompt_prepared.send(
            sender=self.prepare_tools,
            prompt=self.prompt,
            model=self.model,
            function_names=function_names,
            is_resumed=is_resumed,
        )

        self.prep_first_request()

        # after prep_first_request(), which marks every earlier message as one that the chat already has.
        self.report_signed_in_only_tools()


__all__ = ["PreparePromptMixin"]
