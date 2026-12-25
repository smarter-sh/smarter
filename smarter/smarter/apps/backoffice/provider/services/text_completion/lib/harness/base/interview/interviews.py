"""
Hold the LLMClient's Interview, a survey or a quiz, with each person, before the LLM chats with them.

An LLMClient whose manifest names an Interview (``spec.config.interview``) starts it with the first message of each
chat session. From then on, Smarter answers each prompt itself, without calling the LLM: it saves the answer to the
step that waits, decides which step follows (:mod:`smarter.apps.frontoffice.interview.engine`), and replies with that step, which
the chat shows as a question (:mod:`smarter.apps.frontoffice.interview.steps`). The LLM is called only to grade the answer to a
quiz's ``text`` step against its rubric (:mod:`smarter.apps.frontoffice.interview.llm.grading`), and to fill in a step with ``generate``
when the person reaches it
(:mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.interview.generation`). Its tokens
are charged as the prompt.

Once the run is over, finished or out of time, the chat is the LLMClient's ordinary chat: the LLM reads the steps, the
answers and the result in the thread. In a survey, a message that doesn't answer the step that waits goes to the LLM
too, and the step still waits. A quiz asks for the answer again.

Each prompt of the run raises :class:`InterviewTurn` with Smarter's reply, which the harness answers as it does a
cached prompt. It then saves the step that the reply shows, with :meth:`InterviewsMixin.record_interview_step`, once
the reply has its message id.

A prompt that another LLMClient asked (:mod:`smarter.apps.backoffice.llmtool.agents`) skips the Interview: nobody is
there to answer its steps, so the LLM answers the question at once.

Each step of a run also adds a Smarter note to the thread (:mod:`smarter.apps.frontoffice.interview.engine.notes`), which Smarter Chat
displays in sandbox mode, so that the prompt engineer can follow the run from the chat window.
"""

import time
from datetime import timedelta
from typing import Optional, cast

from django.utils import timezone
from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.llmtool.agents.chain import is_asked_by_agent
from smarter.apps.backoffice.llmtool.toolkit_loaders import CART
from smarter.apps.backoffice.prompt.content_choices import content_choices_shown
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
    PromptChatApiInterviewProgress,
)
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
)
from smarter.apps.backoffice.prompt.receivers import prompt_id
from smarter.apps.backoffice.prompt.signals import interview_turn_answered
from smarter.apps.backoffice.prompt.tasks.queue import (
    queue_save_content_choice,
    queue_save_content_choice_answer,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.completions import (
    CompletionsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.content_choices import (
    NOTHING_WAITS,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    message_id_of,
)
from smarter.apps.frontoffice.catalog.cart import (
    Cart,
    CatalogNotLoadedError,
    checkout_errors,
    spec_of,
)
from smarter.apps.frontoffice.interview.engine import (
    Outcome,
    choice_outcome,
    first_step,
    graded_outcome,
    matching_rule,
    next_step_name,
    passed,
    rating_outcome,
    step_named,
    steps_of,
)
from smarter.apps.frontoffice.interview.engine.notes import (
    answered_note,
    asked_note,
    ended_note,
    generated_note,
    generation_failed_note,
    graded_note,
    next_step_note,
    no_attempts_note,
    started_note,
    unanswered_note,
)
from smarter.apps.frontoffice.interview.llm.cart import CartToolkit, cart_instructions
from smarter.apps.frontoffice.interview.llm.generation import fallback_step
from smarter.apps.frontoffice.interview.llm.grading import grading_messages, points_from
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewShowAnswers,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
    END,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    CONFIRM,
    QUOTED,
    REJECTED,
    cart_of,
    check_result,
    confirm_step,
    confirmation_question,
    run_record,
    save_quote,
    saved_quote,
)
from smarter.apps.frontoffice.interview.steps import (
    PICK_AN_OPTION_TEXT,
    answer_for_llm,
    answer_from_text,
    answer_summary,
    attempts_left,
    check_step_answer,
    content_choice_for,
    feedback_text,
    progress_of,
    result_text,
    score_of,
    step_as_shown,
    step_text,
)
from smarter.apps.frontoffice.interview.tasks.queue import queue_save_interview_session
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import reply_message, system_message
from smarter.lib.typing import SmarterDictType, required

from .fields import (
    words_as_saved,
)
from .modes import (
    InterviewModesMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

INTERVIEW_RESPONSE_ID = "interview"
"""The id of a response that Smarter writes for an Interview."""

NO_ATTEMPTS_LEFT_TEXT = "You have taken this quiz as often as it allows."
"""What a quiz says to a user who has used up its ``maxAttempts``."""


def needs_quote(run: InterviewSession) -> bool:
    """
    Return whether an order's quote tool must price it before it is placed.

    :param run: The run, whose confirmation the person answered.
    :returns: True for an order with a quote tool whose quote didn't price it: it failed, or refused the order.
    """
    if not run.interview.quote_tool:
        return False
    quote = saved_quote(run)
    if quote is None:
        return True
    is_priced = quote.status == QUOTED
    return not is_priced


class InterviewTurn(Exception):
    """
    Raised when Smarter answers a prompt with an Interview's step or result, so that the LLM is not called.

    :param response: Smarter's reply.
    """

    def __init__(self, response: ChatCompletion):
        super().__init__(response.id)
        self.response = response


NO_OUTCOME_TYPES = (
    SAMInterviewStepType.CART.value,
    SAMInterviewStepType.CONTENT.value,
    SAMInterviewStepType.FIELD.value,
    SAMInterviewStepType.ATTEST.value,
)
"""The types of step whose answer no rule can name."""

CONFIRMING_MODES = (SAMInterviewMode.ORDER.value, SAMInterviewMode.BOOKING.value)
"""The modes that ask the person to confirm their answers before the run ends."""


class InterviewsMixin(InterviewModesMixin):
    """
    Run the LLMClient's Interview in its chat sessions.

    See the module's docstring.
    """

    interview_run: Optional[InterviewSession] = None
    """
    The session's run through the Interview, once it started.

    The prompt changes it in memory, with its questions and answers, and :meth:`save_interview_run` queues its save
    once, when the prompt ends.
    """

    interview_run_state: Optional[SmarterDictType] = None
    """The run's fields as the prompt loaded them, or None for a run that the prompt started: see :meth:`save_interview_run`."""

    interview_step: Optional[SAMInterviewSpecStep] = None
    """The step that Smarter's reply shows, which :meth:`record_interview_step` saves."""

    interview_progress: Optional[PromptChatApiInterviewProgress] = None
    """How far the person is through the run, for the prompt's response."""

    cart_toolkit: Optional[CartToolkit] = None
    """The cart of an order Interview's cart step, while it waits for the person to check out.

    :meth:`start_cart_turn` sets it, and :meth:`handle_cart` offers its tools, as the toolkit named
    :data:`~smarter.apps.backoffice.llmtool.toolkit_loaders.CART`.
    """

    def interview_of_prompt(self) -> Optional[Interview]:
        """
        Return the Interview of the prompt's LLMClient.

        :returns: The Interview, or None for an LLMClient without one, and for a prompt that another LLMClient
            asked, which nobody is there to take through the Interview.
        """
        if not isinstance(self.prompt, Prompt):
            return None
        if is_asked_by_agent():
            return None
        interview: Optional[Interview] = self.prompt.llmclient.interview
        return interview

    def interview_waits(self) -> bool:
        """
        Return whether the session's Interview has yet to start, or is under way.

        :returns: False for an LLMClient without an Interview, and once the session's run is over.
        """
        self.interview_run = None
        self.interview_run_state = None
        self.interview_step = None
        self.interview_progress = None
        self.interview_usage = None
        self.resource_tools_offered = False
        self.cart_toolkit = None
        self.withdraw_toolkit(CART)
        interview = self.interview_of_prompt()
        if interview is None:
            return False
        runs = InterviewSession.objects.filter(prompt=self.prompt).select_related("interview")
        # the run's questions and their answers, which the steps read, come with it in one more query.
        run = runs.prefetch_related(InterviewSession.prefetch()).first()
        if run is None:
            return True
        self.interview_run = run
        self.interview_run_state = run.state()
        if run.is_over:
            return False
        return True

    def personalization_paused(self) -> bool:
        """
        Whether the visitor's profile is left out of the prompt: while the LLMClient's Interview waits or is under way.

        An Interview asks every person the same questions, and grades them alike, so nothing about one person may
        change them. A visitor's profile applies again once their run is over. A prompt that hasn't loaded the session's
        run, e.g. one that resumes a paused tool call, is treated as under way.

        :returns: True if the LLMClient has an Interview whose run in this session isn't over.
        """
        if self.interview_of_prompt() is None:
            return False
        run = self.interview_run
        if run is None:
            return True
        return not run.is_over

    def handle_interview(self, answer: Optional[PromptChatApiContentChoiceAnswer]) -> None:
        """
        Answer the prompt with the Interview's next step, or its result.

        This runs once the input Guardrails have screened the person's message.

        :param answer: The request's answer to the step that waits, if it has one. Without one, the message's words
            are read as the answer.
        :raises InterviewTurn: With Smarter's reply, unless a survey lets the LLM answer a message that answers nothing.
        :raises SmarterValueError: If the answer is for another question, or doesn't fit the step.
        """
        run = self.interview_run
        if run is None:
            self.start_interview()
            return
        if run.deadline is not None and timezone.now() > run.deadline:
            self.finish_interview(run, InterviewSession.Statuses.TIMED_OUT, [], "its time ran out")
        row = run.waiting_question()
        step: Optional[SAMInterviewSpecStep] = None
        try:
            step = step_named(run.interview, run.current_step)
        except KeyError:
            # the Interview's manifest changed, and the step is gone.
            step = None
        if run.current_step == CONFIRM_STEP and row is not None:
            step = confirm_step(row.question)
        if row is None or step is None:
            reason = f"step {run.current_step} is no longer in its manifest"
            self.finish_interview(run, InterviewSession.Statuses.FINISHED, [], reason)
            return
        # a step that the LLM filled in is answered against what it showed.
        shown = step_as_shown(step, row)
        self.answer_step(run, shown, row, answer)

    def answer_step(
        self,
        run: InterviewSession,
        step: SAMInterviewSpecStep,
        row: ContentChoice,
        answer: Optional[PromptChatApiContentChoiceAnswer],
    ) -> None:
        """
        Save the answer to the step that waits, and reply with the step that follows, or the result.

        :param run: The run.
        :param step: The step that waits.
        :param row: Its question.
        :param answer: The request's answer, if it has one.
        :raises InterviewTurn: With Smarter's reply, unless a survey's step isn't answered.
        :raises SmarterValueError: If the answer is for another question, or doesn't fit the step.
        """
        message = self.input_text or ""
        answer = self.answer_of(run, step, row, answer)
        if answer is None:
            return
        check_step_answer(row, answer)
        picked = self.picked_answer(run, step, answer)
        if picked is None:
            error = self.answer_error(run, step, answer)
            if error:
                self.append_interview_note(unanswered_note(step, False))
                self.ask_step(run, step, [error])
                return
        else:
            # a pick of a validator's suggestion: the answer is the suggestion, which the validator already checked.
            answer = picked
            message = picked.other
        other = self.save_answer(row, answer, message)
        outcome = self.outcome_of(run, step, answer.picks, other)
        row.correct = outcome.correct
        row.points = outcome.points
        queue_save_content_choice_answer(
            required(self.prompt, "prompt").pk,
            row.message_id,
            answer.picks,
            other=other,
            correct=outcome.correct,
            points=outcome.points,
        )
        logger.info("prompt %s has the answer to step %s of an Interview.", prompt_id(self.prompt), step.name)
        summary = answer_summary(step, answer.picks, other)
        self.append_interview_note(answered_note(step, summary, outcome))
        # the LLM reads the answer in words, which only sandbox mode shows: it sees neither the options nor the buttons.
        words = answer_for_llm(step, answer.picks, other)
        if words:
            self.append_message(system_message(words))
        lines: list[str] = []
        if step.name == CONFIRM_STEP:
            self.answer_confirmation(run, answer.picks, lines)
            return
        show_answers = run.interview.quiz_settings.get("showAnswers")
        if show_answers == SAMInterviewShowAnswers.AFTER_EACH.value:
            feedback = feedback_text(step, outcome.correct, outcome.points)
            if feedback:
                lines.append(feedback)
        lines.extend(self.vote_lines(run, step))
        following = next_step_name(run.interview, step, outcome)
        rule = matching_rule(step, outcome)
        self.append_interview_note(next_step_note(step, rule, following))
        if following == END:
            self.end_run(run, lines, "its last step is answered")
            return
        self.ask_step(run, step_named(run.interview, following), lines)

    def not_answered(self, run: InterviewSession, step: SAMInterviewSpecStep) -> None:
        """
        Handle a message that doesn't answer the step that waits.

        :param run: The run.
        :param step: The step that waits.
        :raises InterviewTurn: With the step again, unless the Interview is a survey, whose LLM answers the message.
        """
        is_survey = run.interview.mode == SAMInterviewMode.SURVEY.value
        self.append_interview_note(unanswered_note(step, is_survey))
        if is_survey:
            # the LLM answers, and the step still waits.
            self.interview_progress = progress_of(run)
            return
        self.ask_step(run, step, [PICK_AN_OPTION_TEXT])

    def answer_of(
        self,
        run: InterviewSession,
        step: SAMInterviewSpecStep,
        row: ContentChoice,
        answer: Optional[PromptChatApiContentChoiceAnswer],
    ) -> Optional[PromptChatApiContentChoiceAnswer]:
        """
        Return the answer to the step that waits: the request's, or else the one that the person's words give.

        A message that answers nothing leaves the step waiting: a survey's LLM answers it, and a quiz asks the step
        again (see :meth:`not_answered`). A message to a cart step is always for the LLM, which fills the cart with
        its tools (see :meth:`start_cart_turn`).

        :param run: The run.
        :param step: The step that waits.
        :param row: Its question.
        :param answer: The request's answer, if it has one.
        :returns: The answer, or None if the step still waits, and the LLM answers the message.
        :raises InterviewTurn: With the step again, for a quiz's message that doesn't answer it.
        :raises SmarterValueError: If the request's answer is for another question.
        """
        if answer is not None and answer.smarter_message_id != row.message_id:
            raise SmarterValueError(NOTHING_WAITS)
        if answer is not None:
            return answer
        if step.type == SAMInterviewStepType.CART.value:
            self.start_cart_turn(run, step)
            return None
        message = self.input_text or ""
        answer = answer_from_text(step, row.message_id, message)
        if answer is None:
            self.not_answered(run, step)
        return answer

    def answer_error(
        self, run: InterviewSession, step: SAMInterviewSpecStep, answer: PromptChatApiContentChoiceAnswer
    ) -> str:
        """
        Return what is wrong with an answer that fits its step's question, which Smarter asks the person to fix.

        :param run: The run.
        :param step: The step that waits.
        :param answer: The answer.
        :returns: What a field, a check or an attest step finds wrong with it (see :meth:`mode_answer_error`), what
            an address lacks (see :meth:`field_value_error`, which also keeps a field's typed value), why a cart can't
            be checked out yet (see :meth:`checkout_error`), or empty.
        """
        error = self.mode_answer_error(step, answer)
        if not error and step.type == SAMInterviewStepType.FIELD.value:
            error = self.field_value_error(run, step, answer)
        if not error and step.type == SAMInterviewStepType.CART.value:
            error = self.checkout_error(run)
        return error

    def handle_cart(self) -> None:
        """
        Offer the LLM the cart's tools, while an order Interview's cart step waits.

        The tools look items up in the order's Catalog, change the person's cart, and check it out: see
        :mod:`smarter.apps.frontoffice.interview.llm.cart`. Smarter answers them itself, so they cost nothing but the
        LLM's tokens.
        """
        toolkit = self.cart_toolkit
        if toolkit is None:
            return
        self.offer_toolkit(CART, toolkit)
        self.append_note(f"Smarter added the cart tools of Catalog {toolkit.catalog.name}.")

    def start_cart_turn(self, run: InterviewSession, step: SAMInterviewSpecStep) -> None:
        """
        Let the LLM answer a message to an order's cart step, with the cart's tools.

        The step still waits: it is answered when the cart is checked out, by the LLM's checkout tool (see
        :meth:`after_cart_calls`), or by the person's Check out button.

        :param run: The run.
        :param step: The cart step.
        """
        self.cart_toolkit = CartToolkit(run)
        self.append_interview_note(f"The LLM takes the order of step {step.name}, with the cart tools.")
        self.interview_progress = progress_of(run)

    def checkout_error(self, run: InterviewSession) -> str:
        """
        Return why a run's cart can't be checked out, once it is priced again from its Catalog.

        :param run: A run of an order, whose cart step waits.
        :returns: What to tell the person, e.g. that the cart is empty, or that a price changed, or empty if the cart
            is ready. A cart whose prices changed is saved with the new prices.
        """
        catalog = required(run.interview.catalog, "interview.catalog")
        cart = cart_of(run)
        if cart is None:
            cart = Cart(currency=catalog.currency)
        try:
            spec = spec_of(catalog)
        except CatalogNotLoadedError as e:
            # the Catalog's source hasn't been read yet, so there is nothing to price the cart against.
            return str(e)
        errors = checkout_errors(cart, spec)
        run.cart = cart.model_dump(mode="json")
        text = " ".join(errors)
        return text

    def after_cart_calls(self) -> None:
        """
        After a round of tool calls: end the cart step if one checked the cart out, or show the cart as it is now.

        :raises InterviewTurn: With the step that follows the cart, or the order's confirmation, after a checkout.
        """
        toolkit = self.cart_toolkit
        run = self.interview_run
        if toolkit is None or run is None:
            return
        if not toolkit.checked_out:
            self.interview_progress = progress_of(run)
            return
        self.end_cart_step(run)

    def end_cart_step(self, run: InterviewSession) -> None:
        """
        Answer the cart step, which the LLM checked out, as if the person had pressed its Check out button.

        :param run: The run, whose cart step waits.
        :raises InterviewTurn: With the step that follows the cart, or the order's confirmation.
        """
        self.cart_toolkit = None
        self.withdraw_toolkit(CART)
        row = run.waiting_question()
        if row is None:
            logger.warning("prompt %s: the run checked out a cart step that doesn't wait.", prompt_id(self.prompt))
            return
        step = step_named(run.interview, run.current_step)
        answer = PromptChatApiContentChoiceAnswer(smarter_message_id=row.message_id, picks=[1])
        self.answer_step(run, step, row, answer)

    def save_answer(self, row: ContentChoice, answer: PromptChatApiContentChoiceAnswer, message: str) -> str:
        """
        Give a step's question its answer, which :meth:`answer_step` queues with its grade.

        :param row: The step's question.
        :param answer: The answer, which fits it.
        :param message: The person's message, as the input Guardrails left it.
        :returns: The answer in the person's own words, as it is saved: redacted, if a Guardrail redacted it.
        """
        # an answer that a Guardrail redacted is saved as the LLM reads it: the redacted message.
        other = words_as_saved(answer.other, message)
        # the steps that follow, and the run's progress, score and record, read the answer from the question. "answer"
        # is the related name of ContentChoiceAnswer.content_choice, which Django adds to ContentChoice, so the type
        # checkers don't know it.
        setattr(row, "answer", ContentChoiceAnswer(content_choice=row, picks=answer.picks, other=other))
        return other

    def end_run(self, run: InterviewSession, lines: list[str], reason: str) -> None:
        """
        End a run whose last step is answered: an order or a booking asks the person to confirm it first.

        :param run: The run.
        :param lines: What the reply says first.
        :param reason: Why it ends, for the prompt engineer's note.
        :raises InterviewTurn: With the confirmation, or the result.
        """
        if run.interview.mode in CONFIRMING_MODES:
            # an order with a quote tool is priced first, so that the person confirms its fees and taxes too.
            self.quote_order(run)
            question = confirmation_question(run)
            self.ask_step(run, confirm_step(question), lines)
            return
        self.finish_interview(run, InterviewSession.Statuses.FINISHED, lines, reason)

    def answer_confirmation(self, run: InterviewSession, picks: list[int], lines: list[str]) -> None:
        """
        Finish an order or a booking that the person confirmed, or start it again for them to change it.

        An order whose quote tool hasn't priced it isn't finished: Confirm calls the tool again, and asks the person
        to confirm the priced order.

        :param run: The run.
        :param picks: The answer's picks: 1 confirms, and 2 changes.
        :param lines: What the reply says first.
        :raises InterviewTurn: With the result, or the first step.
        """
        if picks == [1]:
            if needs_quote(run):
                # an order is never placed without its quote: Confirm prices it again, and the person confirms that.
                self.quote_order(run)
                self.ask_step(run, confirm_step(confirmation_question(run)), lines)
                return
            self.finish_interview(run, InterviewSession.Statuses.FINISHED, lines, f"the person chose {CONFIRM}")
            return
        # the changed order is priced again when it is confirmed.
        save_quote(run, None)
        # the record keeps the last answer to each step, so the person's new answers replace the old ones.
        self.ask_step(run, first_step(run.interview), lines)

    def outcome_of(self, run: InterviewSession, step: SAMInterviewSpecStep, picks: list[int], other: str) -> Outcome:
        """
        Return what an answer means, once the LLM has graded a quiz's text answer.

        :param run: The run.
        :param step: The step.
        :param picks: The answer's picks.
        :param other: The answer of the person's own.
        :returns: The outcome.
        """
        if step.type == SAMInterviewStepType.TEXT.value:
            if run.interview.mode == SAMInterviewMode.QUIZ.value and step.rubric:
                points = self.grade(step, other)
                return graded_outcome(step, points)
            return Outcome()
        if step.type in NO_OUTCOME_TYPES:
            return Outcome()
        if step.type == SAMInterviewStepType.CHECK.value:
            return Outcome(answers=[check_result(picks)])
        if step.type == SAMInterviewStepType.RATING.value:
            return rating_outcome(picks[0])
        return choice_outcome(step, picks, other)

    def grade(self, step: SAMInterviewSpecStep, answer: str) -> float:
        """
        Have the LLMClient's model grade an answer against the step's rubric.

        Its tokens are charged with Smarter's reply: see :attr:`interview_usage`.

        :param step: A quiz's text step.
        :param answer: The person's answer.
        :returns: The points that it earned.
        """
        completions_kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: grading_messages(step, answer),
        }
        # the harness that this mixin is part of also sends requests with CompletionsMixin, which comes later in its
        # method resolution order: see SmarterHarness. cast() says so to the type checker.
        harness = cast(CompletionsMixin, self)
        response = harness.create_completion(completions_kwargs)
        self.add_interview_usage(response.usage)
        reply = ""
        if response.choices:
            reply = response.choices[0].message.content or ""
        points = points_from(reply, step)
        tokens = 0
        if response.usage is not None:
            tokens = response.usage.total_tokens
        self.append_interview_note(graded_note(step, points, tokens))
        logger.info("prompt %s: the LLM gave an answer %s of %s points.", prompt_id(self.prompt), points, step.score)
        return points

    def start_interview(self) -> None:
        """
        Start the Interview, and reply with its first step.

        :raises InterviewTurn: With the first step, or with the reason why a quiz can't be taken again.
        """
        prompt = required(self.prompt, "prompt")
        interview = required(self.interview_of_prompt(), "interview")
        llmclient_id = prompt.llmclient_id  # type: ignore[attr-defined]
        if not attempts_left(interview, llmclient_id, prompt.end_user):
            self.append_interview_note(no_attempts_note(interview))
            raise self.interview_turn(NO_ATTEMPTS_LEFT_TEXT)
        refusal = self.mode_refusal(interview, prompt)
        if refusal:
            self.append_interview_note(f"Interview {interview.name} doesn't start: {refusal}")
            raise self.interview_turn(refusal)
        attempt = 1
        if prompt.end_user:
            earlier = InterviewSession.objects.filter(
                interview=interview, prompt__llmclient_id=llmclient_id, prompt__end_user=prompt.end_user
            ).count()
            attempt = earlier + 1
        deadline = None
        minutes = interview.quiz_settings.get("timeLimitMinutes")
        if minutes:
            deadline = timezone.now() + timedelta(minutes=minutes)
        step = first_step(interview)
        # the run starts with no current step: ask_step() records the first step as it records each one that follows,
        # and gives the LLM a cart step's instructions when the first step is a cart.
        run = InterviewSession(prompt=prompt, interview=interview, attempt=attempt, current_step="", deadline=deadline)
        self.interview_run = run
        logger.info("prompt %s starts Interview %s, attempt %s.", prompt_id(prompt), interview.pk, attempt)
        self.append_interview_note(started_note(run))
        self.ask_step(run, step, [])

    def ask_step(self, run: InterviewSession, step: SAMInterviewSpecStep, lines: list[str]) -> None:
        """
        Reply with a step, which the LLM fills in first if it has ``generate``.

        :param run: The run.
        :param step: The step to show.
        :param lines: What the reply says first, e.g. whether the last answer was right.
        :raises InterviewTurn: With the step, or with the step after it, or the result, if the LLM fails to fill it in
            and it has no options of its own.
        """
        is_new_step = run.current_step != step.name
        if is_new_step:
            run.current_step = step.name
        if is_new_step and step.type == SAMInterviewStepType.CART.value:
            # the LLM reads how to take the order once, when the person reaches the cart, and it stays in the thread.
            catalog = required(run.interview.catalog, "interview.catalog")
            self.append_message(system_message(cart_instructions(step, catalog)))
        if step.generate:
            shown = self.shown_step(step)
            if shown is None:
                self.skip_step(run, step, lines)
                return
            step = shown
        if step.type == SAMInterviewStepType.OUTCOME.value:
            # an outcome answers the person, and ends the run.
            self.append_interview_note(asked_note(step))
            texts = list(lines)
            texts.append(step.prompt)
            reason = f"it reached outcome {step.name}"
            self.finish_interview(run, InterviewSession.Statuses.FINISHED, texts, reason, outcome=step)
            return
        self.interview_step = step
        self.append_interview_note(asked_note(step))
        texts = list(lines)
        texts.append(step_text(step, content_choices_shown(), run.interview.currency))
        raise self.interview_turn("\n\n".join(texts))

    def shown_step(self, step: SAMInterviewSpecStep) -> Optional[SAMInterviewSpecStep]:
        """
        Return a step with ``generate`` as the LLM filled it in, or as its manifest declares it if the LLM failed.

        :param step: The step.
        :returns: The step to show, or None if the LLM failed, and the step has no options of its own.
        """
        tokens_before = 0
        if self.interview_usage is not None:
            tokens_before = self.interview_usage.total_tokens
        shown, tools_called, reason = self.generate_step(step)
        if shown is not None:
            tokens = 0
            if self.interview_usage is not None:
                tokens = self.interview_usage.total_tokens - tokens_before
            self.append_interview_note(generated_note(step, tools_called, tokens))
            return shown
        fallback = fallback_step(step)
        self.append_interview_note(generation_failed_note(step, reason, fallback is not None))
        return fallback

    def skip_step(self, run: InterviewSession, step: SAMInterviewSpecStep, lines: list[str]) -> None:
        """
        Go on past a step that can't be shown, as though it was answered with nothing.

        :param run: The run.
        :param step: The step.
        :param lines: What the reply says first.
        :raises InterviewTurn: With the step that follows, or the result.
        """
        outcome = Outcome()
        following = next_step_name(run.interview, step, outcome)
        rule = matching_rule(step, outcome)
        self.append_interview_note(next_step_note(step, rule, following))
        if following == END:
            self.end_run(run, lines, f"step {step.name} was skipped")
            return
        self.ask_step(run, step_named(run.interview, following), lines)

    def finish_interview(
        self,
        run: InterviewSession,
        status: str,
        lines: list[str],
        reason: str,
        outcome: Optional[SAMInterviewSpecStep] = None,
    ) -> None:
        """
        End a run, save its record, send it to the Interview's ``submit.tool`` if it finished, and reply with its.

        result.

        :param run: The run.
        :param status: ``finished``, or ``timed_out``.
        :param lines: What the reply says first, e.g. whether the last answer was right.
        :param reason: Why it ended, as a clause for the prompt engineer's note, e.g. that its time ran out.
        :param outcome: A triage's outcome step, which ended it.
        :raises InterviewTurn: With the result, or, if the submit tool refused a booking, with its step again.
        """
        run.status = status
        run.current_step = ""
        run.finished_at = timezone.now()
        if run.interview.mode == SAMInterviewMode.QUIZ.value:
            score, max_score = score_of(run)
            run.score = score
            run.max_score = max_score
            run.passed = passed(run.interview, score, max_score)
        record = run_record(run, outcome)
        if status == InterviewSession.Statuses.FINISHED:
            record.submission = self.submit_record(run, record)
        submission = record.submission
        if submission is not None and submission.status == REJECTED:
            self.append_interview_note(f"The submit tool refused the record: {submission.reason}")
            if run.interview.mode == SAMInterviewMode.BOOKING.value:
                self.offer_again(run, lines, submission.reason)
        if submission is not None and submission.status != REJECTED:
            run.submitted_at = timezone.now()
        run.result = record.model_dump(mode="json")
        logger.info("prompt %s: its Interview run is %s.", prompt_id(self.prompt), status)
        self.append_interview_note(ended_note(run, reason))
        self.interview_step = None
        texts = list(lines)
        texts.append(result_text(run))
        texts.extend(self.result_lines(run, record))
        raise self.interview_turn("\n\n".join(texts))

    def offer_again(self, run: InterviewSession, lines: list[str], reason: str) -> None:
        """
        Ask a booking's step again, which the LLM fills in afresh, once the submit tool refused the person's choice.

        :param run: The run, which is still under way.
        :param lines: What the reply says first.
        :param reason: Why the tool refused it, e.g. that the time was taken.
        :raises InterviewTurn: With the step: the last one that the LLM fills in, or the first one.
        """
        step = first_step(run.interview)
        for each in steps_of(run.interview):
            if each.generate is not None:
                step = each
        run.status = InterviewSession.Statuses.IN_PROGRESS
        run.finished_at = None
        texts = list(lines)
        texts.append(f"That didn't work: {reason or 'the booking was refused.'} Please choose again.")
        self.ask_step(run, step, texts)

    def interview_turn(self, content: str) -> InterviewTurn:
        """
        Return the exception that answers the prompt with Smarter's reply.

        The reply is charged with the tokens of the LLM's requests, if it graded an answer or filled in a step.

        :param content: The reply.
        :returns: The exception, to raise.
        """
        # what a person is asked depends on their answers, so it is never cached.
        self.prompt_cacheable = False
        if self.interview_run is not None:
            self.interview_progress = progress_of(self.interview_run)
        usage = self.interview_usage
        if usage is None:
            usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
        created_time = int(time.time())
        choice = Choice(message=reply_message(content), finish_reason="stop", index=0)
        response = ChatCompletion(
            id=INTERVIEW_RESPONSE_ID,
            model=self.model or "unknown",
            choices=[choice],
            usage=usage,
            system_fingerprint=f"{INTERVIEW_RESPONSE_ID}_{created_time}",
            created=created_time,
            object="chat.completion",
        )
        return InterviewTurn(response)

    def record_interview_step(self) -> None:
        """
        Save the step that Smarter's reply shows, as a question that waits for its answer.

        This runs once the reply is in the thread, with its message id.
        """
        step = self.interview_step
        run = self.interview_run
        step_name = step.name if step is not None else None
        interview_turn_answered.send(sender=self.record_interview_step, prompt=self.prompt, step=step_name)
        if step is None or run is None:
            return
        message_id = ""
        for message in reversed(self.messages or []):
            if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
                message_id = message_id_of(message)
                break
        choice = content_choice_for(step, message_id, run.interview.currency)
        row = ContentChoice(
            prompt=required(self.prompt, "prompt"),
            message_id=message_id,
            kind=choice.kind,
            question=choice.question,
            # an option keeps only the fields that it sets: an order's item has a price, and other options don't.
            options=[option.model_dump(mode="json", exclude_none=True) for option in choice.options],
            min_picks=choice.min_picks,
            max_picks=choice.max_picks,
            allow_other=choice.allow_other,
            step=step.name,
        )
        run.add_question(row)
        queue_save_content_choice(row, interview=True)
        self.content_choice = choice
        self.interview_progress = progress_of(run)

    def save_interview_run(self) -> None:
        """
        Queue the save of the session's Interview run, if the prompt started it or changed it.

        The prompt changes the run in memory: its step, cart, values, quote, score and record. This queues them once,
        when the prompt ends, so that the person's reply never waits for the database. See
        :func:`~smarter.apps.frontoffice.interview.tasks.queue.queue_save_interview_session`.
        """
        run = self.interview_run
        if run is None:
            return
        state = run.state()
        if state == self.interview_run_state:
            return
        queue_save_interview_session(run)
        self.interview_run_state = state


__all__ = ["CONFIRMING_MODES", "INTERVIEW_RESPONSE_ID", "InterviewTurn", "InterviewsMixin", "NO_ATTEMPTS_LEFT_TEXT"]
