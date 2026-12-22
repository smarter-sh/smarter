"""
Pause a prompt while the person answers a question of the LLM's that has options to pick from.

:mod:`smarter.apps.backoffice.prompt.content_choices` describes the questions, and the tools with which the LLM asks them. When
the LLM calls one, the harness first answers the other tool calls of the same round, and then pauses. The question is
saved (:class:`~smarter.apps.backoffice.prompt.models.ContentChoice`), the prompt's response carries it, and the conversation's
thread is saved with its tool call unanswered, as it is for a call that needs the person's confirmation.

The session's next prompt is an ordinary one, whose message says in words what the person picked. If it also has a
``smarter_content_choice_answer``, the harness answers the tool call with it, and saves it
(:class:`~smarter.apps.backoffice.prompt.models.ContentChoiceAnswer`). If it has none, the person skipped the question.

The person reads the question as they do a reply, so the LLMClient's output Guardrails screen it. The input Guardrails
screen the message that answers it.
"""

from typing import Optional

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
)
from pydantic import ValidationError

from smarter.apps.backoffice.prompt.content_choices import (
    ASK_MULTIPLE_CHOICE,
    CONTENT_CHOICE_FUNCTIONS,
    NOT_OFFERED_TEXT,
    OFFER_PAIR,
    ONE_QUESTION_TEXT,
    answer_text,
    check_answer,
    content_choice_of,
    content_choices_shown,
    multiple_choice_tool,
    pair_tool,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceAnswer,
    PromptChatApiContentChoiceOption,
)
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
)
from smarter.apps.backoffice.prompt.receivers import llm_tool_presented, prompt_id
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.const import (
    BLOCKED_TOOL_CALL_PLACEHOLDER,
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.tool_calls import (
    ToolCallsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    calling_message_id,
    pending_tool_calls,
    tool_result_message,
)
from smarter.apps.backoffice.provider.services.text_completion.utils import (
    get_request_body,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper
from smarter.lib.openai.messages import reply, reply_texts
from smarter.lib.openai.model_quirks import (
    REASONING_EFFORT_NONE,
    TOOLS_REJECT_REASONING_EFFORT_MODELS,
    TOOLS_REQUIRE_NO_REASONING_MODELS,
    TOOLS_UNSUPPORTED_MODELS,
)
from smarter.lib.typing import required

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)

NOTHING_WAITS = "No question waits for this answer in this session."
"""The error of an answer to a question that was answered or skipped already, e.g. in another browser tab."""


class ContentChoicesMixin(ToolCallsMixin):
    """
    Offer the LLM the tools that ask the person a question, pause the prompt for one, and take its answer.

    See the module's docstring.
    """

    content_choice_tools: tuple[str, ...] = ()
    """The names of the question tools that the current prompt offers the LLM."""

    answered_choice: Optional[ContentChoice] = None
    """The question that the current prompt answers, if any.

    See :meth:`answer_content_choice`.
    """

    def handle_content_choices(self) -> None:
        """
        Offer the LLM the question tools, if the chat can display the questions and the model can ask them.

        The LLM decides during the conversation whether to ask one. It can offer a pair only if people can like and
        dislike the LLMClient's answers (``spec.config.feedback``), because that is how they pick one of a pair.

        This runs after the prompt's other tools are added. See :meth:`model_can_ask`.
        """
        self.content_choice_tools = ()
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        if llmclient is None or not content_choices_shown() or not self.model_can_ask():
            return
        tools = [multiple_choice_tool()]
        if llmclient.feedback_buttons or llmclient.feedback_swipe:
            tools.append(pair_tool())
        if self.tools is None:
            self.tools = []
        for tool in tools:
            self.tools.append(tool)
            llm_tool_presented.send(sender=self.handle_content_choices, tool=tool, plugin=None)
        self.content_choice_tools = tuple(tool["function"]["name"] for tool in tools)

    def model_can_ask(self) -> bool:
        """
        Return whether the prompt's model can be offered the question tools, at no cost to what its owner asked for.

        Some reasoning models don't reason in a request that offers tools. If the LLMClient's manifest sets a
        ``defaultReasoningEffort``, and the prompt has no other tools, the model keeps reasoning, and asks its questions
        in plain text.

        :returns: False for a model that can't use tools, or that would stop reasoning because of the questions alone.
        """
        model = str(self.model)
        if model in TOOLS_UNSUPPORTED_MODELS:
            return False
        reasoning_effort = getattr(self, "reasoning_effort", None)
        if self.tools or reasoning_effort in (None, "", REASONING_EFFORT_NONE):
            return True
        stops_reasoning = model in TOOLS_REQUIRE_NO_REASONING_MODELS or model in TOOLS_REJECT_REASONING_EFFORT_MODELS
        return not stops_reasoning

    def is_question(self, function_name: str) -> bool:
        """
        Return whether a function is one with which the LLM asks the person a question.

        :param function_name: The function that the LLM called.
        :returns: True for a question tool, whether or not the prompt offers it.
        """
        return function_name in CONTENT_CHOICE_FUNCTIONS

    def ask_one_question(self, tool_calls: list[ChatCompletionMessageToolCall]) -> bool:
        """
        Ask the person the first valid question of a tool round, whose other calls are answered already.

        Each of the others is answered with the reason why it wasn't shown, so that the question that waits is the only
        call without an answer.

        :param tool_calls: The calls of the question tools.
        :returns: True if a question waits for its answer, False if there was none to ask.
        """
        asked: Optional[PromptChatApiContentChoice] = None
        asked_by: Optional[ChatCompletionMessageToolCall] = None
        for tool_call in tool_calls:
            # what the LLM reads of a question depends on the moment, so its answer is never cached.
            self.prompt_cacheable = False
            if asked is not None:
                self.refuse_question(tool_call, ONE_QUESTION_TEXT)
                continue
            asked = self.question_of(tool_call)
            asked_by = tool_call
        if asked is None or asked_by is None:
            return False
        self.pause_for_answer(asked, asked_by)
        return True

    def refuse_question(self, tool_call: ChatCompletionMessageToolCall, reason: str) -> None:
        """
        Tell the LLM why one of its questions was not shown.

        :param tool_call: The call that asked it.
        :param reason: The reason.
        """
        message = tool_result_message(reason, tool_call_id=tool_call.id, name=tool_call.function.name)
        self.append_message(message)

    def question_of(self, tool_call: ChatCompletionMessageToolCall) -> Optional[PromptChatApiContentChoice]:
        """
        Return the question that a tool call asks, screened by the output Guardrails.

        :param tool_call: The call.
        :returns: The question, or None if it can't be shown, and the LLM was told why.
        """
        function_name = tool_call.function.name
        if function_name not in self.content_choice_tools:
            self.refuse_question(tool_call, NOT_OFFERED_TEXT)
            return None
        message_id = calling_message_id(self.messages or [], tool_call.id)
        try:
            arguments = json.loads(tool_call.function.arguments or "{}")
            choice = content_choice_of(function_name, arguments, message_id)
        except json.JSONDecodeError:
            self.refuse_question(tool_call, "The question was not shown, because its arguments are not JSON.")
            return None
        except SmarterValueError as e:
            logger.info("the LLM's call of %s is not a valid question.", function_name)
            self.refuse_question(tool_call, e.message)
            return None
        screened = self.screen_question(choice)
        if screened is None:
            self.refuse_question(tool_call, BLOCKED_TOOL_CALL_PLACEHOLDER)
        return screened

    def screen_question(self, choice: PromptChatApiContentChoice) -> Optional[PromptChatApiContentChoice]:
        """
        Run the output Guardrails on what the person would read: the question, and each option's title and content.

        :param choice: The question.
        :returns: The question, redacted if a Guardrail redacted it, or None if one blocked it.
        """
        texts = [choice.question]
        for option in choice.options:
            texts.append(option.title)
            texts.append(option.content)
        screened = self.handle_output_guardrails(reply(texts))
        if screened.choices[0].finish_reason == "content_filter":
            return None
        screened_texts = reply_texts(screened)
        if screened_texts == texts:
            return choice
        options = []
        # after the question, each option has two texts: its title, then its content.
        for i in range(1, len(screened_texts), 2):
            option = PromptChatApiContentChoiceOption(title=screened_texts[i], content=screened_texts[i + 1])
            options.append(option)
        redacted = choice.model_copy(update={"question": screened_texts[0], "options": options})
        return redacted

    def pause_for_answer(self, choice: PromptChatApiContentChoice, tool_call: ChatCompletionMessageToolCall) -> None:
        """
        Save a question, and stop the prompt until the person answers or skips it.

        :param choice: The question.
        :param tool_call: The call that asked it.
        """
        ContentChoice.objects.create(
            prompt=required(self.prompt, "prompt"),
            message_id=choice.smarter_message_id,
            tool_call_id=tool_call.id,
            kind=choice.kind,
            question=choice.question,
            # an option keeps only the fields that it sets: an order's item has a price, and other options don't.
            options=[option.model_dump(mode="json", exclude_none=True) for option in choice.options],
            min_picks=choice.min_picks,
            max_picks=choice.max_picks,
            allow_other=choice.allow_other,
        )
        self.content_choice = choice
        self.append_note("Waiting for you to answer the question, or to send a new message instead.")
        logger.info("prompt %s waits for the answer to a %s question.", prompt_id(self.prompt), choice.kind)

    def requested_answer(self) -> Optional[PromptChatApiContentChoiceAnswer]:
        """
        Return the request's answer to the question that waits, if it has one.

        :returns: The answer, or None for a prompt without one.
        :raises SmarterValueError: If the request's ``smarter_content_choice_answer`` is not an answer.
        """
        if not self.data:
            return None
        request_body = get_request_body(data=self.data)
        value = request_body.get(_InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY)
        if value is None:
            return None
        try:
            answer = PromptChatApiContentChoiceAnswer.model_validate(value)
        except ValidationError as e:
            raise SmarterValueError(
                f"The request's {_InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY} must have a smarter_message_id, and "
                "a list of picks."
            ) from e
        return answer

    def answer_content_choice(self, answer: PromptChatApiContentChoiceAnswer) -> None:
        """
        Answer the tool call of the question that waits, before the person's message is added to the thread.

        :param answer: The person's answer.
        :raises SmarterValueError: If no such question waits, or the answer doesn't fit it.
        """
        pending = {tool_call["id"] for tool_call in pending_tool_calls(self.messages or [])}
        choice = ContentChoice.objects.filter(prompt=self.prompt, message_id=answer.smarter_message_id).first()
        if choice is None or choice.tool_call_id not in pending:
            raise SmarterValueError(NOTHING_WAITS)
        check_answer(choice, answer)
        if answer.other and answer.other not in (self.input_text or ""):
            raise SmarterValueError("The prompt's message must contain the answer that the person wrote themselves.")
        text = answer_text(choice, answer)
        name = OFFER_PAIR if choice.kind == ContentChoice.Kinds.PAIR else ASK_MULTIPLE_CHOICE
        self.append_message(tool_result_message(text, tool_call_id=choice.tool_call_id, name=name))
        self.answered_choice = choice

    def save_content_choice_answer(self, answer: PromptChatApiContentChoiceAnswer) -> None:
        """
        Save the person's answer, once the input Guardrails have accepted their message.

        An answer of the person's own that a Guardrail redacted is saved as the LLM reads it: the redacted message.

        :param answer: The answer, which :meth:`answer_content_choice` accepted.
        """
        choice = required(self.answered_choice, "answered_choice")
        message = self.input_text or ""
        other = answer.other
        if other and other not in message:
            other = message
        ContentChoiceAnswer.objects.create(
            content_choice=choice, picks=answer.picks, other=other, no_opinion=answer.no_opinion
        )
        logger.info("prompt %s has the answer to question %s.", prompt_id(self.prompt), choice.pk)


__all__ = ["ContentChoicesMixin", "NOTHING_WAITS"]
